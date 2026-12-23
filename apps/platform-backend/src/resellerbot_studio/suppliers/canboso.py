import json
import re
from decimal import Decimal
from typing import Any

import httpx

from resellerbot_studio.suppliers.base import (
    ExternalSupplierProduct,
    OrderLookupResult,
    PurchaseRequest,
    PurchaseResult,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    decimal_to_vnd_amount,
    install_httpx_log_sanitizer,
    normalize_supplier_base_url,
    parse_retry_after,
    parse_supplier_number,
    to_vnd_amount,
    validate_supplier_json_response,
)

_CANBOSO_STRIP_SUFFIXES = ("/api/swagger/index.html", "/api/swagger")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_GENERIC_ALLOWED_FIELDS: frozenset[str] = frozenset(
    {"customer_email", "email", "phone", "target", "customer_accounts", "slot_months"}
)
_PENDING_FULFILLMENT_STATES: frozenset[str] = frozenset(
    {"pending", "processing", "waiting_seller", "waiting", "queued", "paid"}
)
_TERMINAL_FAILURE_STATES: frozenset[str] = frozenset(
    {"failed", "cancelled", "canceled", "rejected", "refunded"}
)
_COMPLETED_FULFILLMENT_STATES: frozenset[str] = frozenset(
    {"fulfilled", "completed", "delivered", "activated"}
)
_SERVICE_PRODUCT_TYPES: frozenset[str] = frozenset(
    {"slot", "slot_chatgpt_business", "upgrade_account"}
)
_OUT_OF_STOCK_MARKERS: tuple[str, ...] = (
    "out_of_stock",
    "out of stock",
    "sold out",
    "insufficient stock",
    "no stock",
    "het hang",
)
_INSUFFICIENT_BALANCE_MARKERS: tuple[str, ...] = (
    "insufficient_balance",
    "insufficient balance",
    "not enough balance",
    "low balance",
    "khong du so du",
)


def _clean_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_nonnegative_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, Decimal) and value.is_finite():
        return max(0, int(value))
    parsed = parse_supplier_number(value)
    return max(0, int(parsed)) if parsed is not None else 0


def _parse_json_decimal(response: httpx.Response) -> Any:
    return json.loads(response.text, parse_float=Decimal)


def _format_decimal_amount(value: Decimal | int | str) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value).strip()


def _extract_error_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    parts: list[str] = []
    for key in ("code", "errorCode", "error_code", "error", "message", "detail"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip().lower())
        elif isinstance(val, dict):
            for nested in ("code", "message"):
                nval = val.get(nested)
                if isinstance(nval, str) and nval.strip():
                    parts.append(nval.strip().lower())
    return " ".join(parts)


def _classify_business_rejection(payload: Any, *, default_code: str) -> str:
    error_text = _extract_error_text(payload)
    if any(marker in error_text for marker in _OUT_OF_STOCK_MARKERS):
        return "supplier_out_of_stock"
    if any(marker in error_text for marker in _INSUFFICIENT_BALANCE_MARKERS):
        return "supplier_insufficient_balance"
    return default_code


def _validate_email_value(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise SupplierError(f"{key} must be an email string.", code="invalid_requirement_answer")
    cleaned = value.strip().lower()
    if (
        not cleaned
        or len(cleaned) > 254
        or _CONTROL_CHAR_RE.search(cleaned)
        or cleaned.count("@") != 1
        or not _EMAIL_RE.match(cleaned)
    ):
        raise SupplierError(f"{key} must be a valid email.", code="invalid_requirement_answer")
    return cleaned


def _validate_slot_months(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 120):
        raise SupplierError(
            "slot_months must be a positive integer.", code="invalid_requirement_answer"
        )
    return value


def _validate_accounts(value: Any, quantity: int) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise SupplierError(
            "customer_accounts must be a list of strings.", code="invalid_requirement_answer"
        )
    cleaned_items: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise SupplierError(
                "customer_accounts entries must be strings.", code="invalid_requirement_answer"
            )
        cleaned = item.strip()
        if not cleaned or len(cleaned) > 254 or _CONTROL_CHAR_RE.search(cleaned):
            raise SupplierError(
                "customer_accounts entries must be non-empty.", code="invalid_requirement_answer"
            )
        folded = cleaned.casefold()
        if folded in seen:
            raise SupplierError(
                "customer_accounts entries must be unique.", code="invalid_requirement_answer"
            )
        seen.add(folded)
        cleaned_items.append(cleaned)
    if len(cleaned_items) != quantity:
        raise SupplierError(
            "customer_accounts count must match quantity.", code="invalid_requirement_answer"
        )
    return cleaned_items


def _validate_plain_field(value: Any, key: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise SupplierError(f"{key} must be a string.", code="invalid_requirement_answer")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len or _CONTROL_CHAR_RE.search(cleaned):
        raise SupplierError(
            f"{key} must be 1..{max_len} printable characters.",
            code="invalid_requirement_answer",
        )
    return cleaned


def _build_purchase_payload(api_key: str, request: PurchaseRequest) -> tuple[str, dict[str, Any]]:
    if not isinstance(request.idempotency_key, str):
        raise SupplierError("Invalid idempotency key.", code="invalid_idempotency_key")
    idem_key = request.idempotency_key.strip()
    if not (8 <= len(idem_key) <= 128) or _CONTROL_CHAR_RE.search(idem_key):
        raise SupplierError(
            "Idempotency key must be 8..128 printable characters.",
            code="invalid_idempotency_key",
        )

    product_id = (
        request.external_product_id.strip() if isinstance(request.external_product_id, str) else ""
    )
    if not product_id or len(product_id) > 120 or _CONTROL_CHAR_RE.search(product_id):
        raise SupplierError("Invalid external product id.", code="invalid_product_id")

    if isinstance(request.quantity, bool) or not isinstance(request.quantity, int):
        raise SupplierError("Quantity must be a positive integer.", code="invalid_quantity")
    if request.quantity < 1 or request.quantity > 100:
        raise SupplierError("Quantity must be between 1 and 100.", code="invalid_quantity")

    payload: dict[str, Any] = {
        "key": api_key,
        "product_id": product_id,
        "quantity": request.quantity,
    }
    answers = request.answers or {}
    if not isinstance(answers, dict):
        raise SupplierError("Purchase answers must be a dict.", code="invalid_requirement_answer")

    ptype = (request.product_type or "account").strip().lower()
    if ptype == "slot":
        if request.quantity != 1:
            raise SupplierError("slot products require quantity=1.", code="invalid_quantity")
        allowed = {"customer_email", "email"}
        if set(answers) - allowed:
            raise SupplierError(
                "Unexpected field for slot product.", code="invalid_requirement_answer"
            )
        raw_email = (
            answers.get("customer_email") if "customer_email" in answers else answers.get("email")
        )
        payload["customer_email"] = _validate_email_value(raw_email, "customer_email")
    elif ptype == "slot_chatgpt_business":
        if request.quantity != 1:
            raise SupplierError(
                "slot_chatgpt_business products require quantity=1.", code="invalid_quantity"
            )
        allowed = {"customer_email", "email", "slot_months"}
        if set(answers) - allowed:
            raise SupplierError(
                "Unexpected field for slot_chatgpt_business product.",
                code="invalid_requirement_answer",
            )
        raw_email = (
            answers.get("customer_email") if "customer_email" in answers else answers.get("email")
        )
        payload["customer_email"] = _validate_email_value(raw_email, "customer_email")
        payload["slot_months"] = _validate_slot_months(answers.get("slot_months"))
    elif ptype == "upgrade_account":
        if set(answers) - {"customer_accounts"}:
            raise SupplierError(
                "Unexpected field for upgrade_account product.",
                code="invalid_requirement_answer",
            )
        payload["customer_accounts"] = _validate_accounts(
            answers.get("customer_accounts"), request.quantity
        )
    else:
        unexpected = set(answers) - _GENERIC_ALLOWED_FIELDS
        if unexpected:
            raise SupplierError(
                "Unexpected field in purchase answers.", code="invalid_requirement_answer"
            )
        if "customer_email" in answers and answers["customer_email"] is not None:
            payload["customer_email"] = _validate_email_value(
                answers["customer_email"], "customer_email"
            )
        elif "email" in answers and answers["email"] is not None:
            payload["customer_email"] = _validate_email_value(answers["email"], "email")
        if "phone" in answers and answers["phone"] is not None:
            payload["phone"] = _validate_plain_field(answers["phone"], "phone", 32)
        if "target" in answers and answers["target"] is not None:
            payload["target"] = _validate_plain_field(answers["target"], "target", 200)
        if "customer_accounts" in answers and answers["customer_accounts"] is not None:
            payload["customer_accounts"] = _validate_accounts(
                answers["customer_accounts"], request.quantity
            )
        if "slot_months" in answers and answers["slot_months"] is not None:
            payload["slot_months"] = _validate_slot_months(answers["slot_months"])

    return idem_key, payload


def _extract_delivered_accounts(payload: dict[str, Any]) -> tuple[str, ...]:
    delivery = payload.get("delivery")
    if not isinstance(delivery, dict):
        return ()
    raw_accounts = delivery.get("accounts")
    if not isinstance(raw_accounts, list):
        return ()
    items: list[str] = []
    for entry in raw_accounts:
        if isinstance(entry, str):
            text = entry.strip()
            if text:
                items.append(text)
    return tuple(items)


class CanbosoV2Adapter:
    """Adapter for Canboso Buyer API v2.3.0."""

    supports_purchase: bool = True

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        usd_to_vnd_rate: int = 25_000,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        install_httpx_log_sanitizer()
        self._base_url = normalize_supplier_base_url(
            api_url, strip_suffixes=_CANBOSO_STRIP_SUFFIXES
        )
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise SupplierAuthError("Supplier API key is missing.")
        self._api_key = cleaned_key
        self._usd_to_vnd_rate = max(1, int(usd_to_vnd_rate))
        self._transport = transport
        self._timeout = timeout

    async def _get_json(self, endpoint_path: str) -> dict[str, Any]:
        url = f"{self._base_url}{endpoint_path}"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = await client.get(url, params={"key": self._api_key})
        except httpx.HTTPError:
            raise SupplierNetworkError("Supplier API request failed") from None

        return validate_supplier_json_response(response)

    def _to_vnd(self, amount: float, currency: str, *, minimum: int = 0) -> int:
        return to_vnd_amount(
            amount,
            currency,
            usd_to_vnd_rate=self._usd_to_vnd_rate,
            minimum=minimum,
        )

    async def fetch_balance(self) -> SupplierBalance:
        payload = await self._get_json("/api/v2/telegram-buyer/balance")
        data = payload
        if "balance" not in data and isinstance(payload.get("data"), dict):
            data = payload["data"]
        raw_balance = parse_supplier_number(data.get("balance"))
        if raw_balance is None:
            raise SupplierError("Supplier balance response is missing balance.")
        currency = str(data.get("currency") or "VND").strip().upper() or "VND"
        balance_vnd = self._to_vnd(raw_balance, currency, minimum=0)
        updated_at = str(data["updatedAt"]) if data.get("updatedAt") is not None else None
        return SupplierBalance(
            balance_vnd=balance_vnd,
            raw_balance=raw_balance,
            currency=currency,
            updated_at=updated_at,
        )

    async def test_connection(self) -> SupplierBalance:
        return await self.fetch_balance()

    def _parse_cost_fields(self, payment: Any) -> tuple[str | None, str | None, int | None]:
        if not isinstance(payment, dict):
            return None, None, None
        raw_amount = payment.get("amount")
        if raw_amount is None or isinstance(raw_amount, bool):
            return None, None, None
        currency = str(payment.get("currency") or "VND").strip().upper() or "VND"
        try:
            cost_vnd = decimal_to_vnd_amount(
                raw_amount,
                currency,
                usd_to_vnd_rate=self._usd_to_vnd_rate,
                minimum=0,
            )
        except ValueError:
            return None, None, None
        return _format_decimal_amount(raw_amount), currency, cost_vnd

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        idem_key, payload = _build_purchase_payload(self._api_key, request)
        url = f"{self._base_url}/api/v2/telegram-buyer/purchase"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    url,
                    headers={"Idempotency-Key": idem_key},
                    json=payload,
                )
        except httpx.HTTPError:
            return PurchaseResult(
                status="unknown",
                error_code="supplier_network_error",
                message="Supplier purchase request failed.",
            )

        status_code = response.status_code
        if 300 <= status_code < 400:
            return PurchaseResult(
                status="unknown",
                error_code="supplier_redirect",
                message="Unexpected redirect from supplier.",
            )

        if status_code == 429:
            return PurchaseResult(
                status="unknown",
                error_code="supplier_rate_limited",
                retry_after=parse_retry_after(response),
                message="Supplier API rate limit exceeded.",
            )

        if status_code in (401, 403):
            return PurchaseResult(
                status="rejected",
                error_code="supplier_auth_failed",
                message="Supplier API authentication failed.",
            )

        if status_code == 404:
            return PurchaseResult(
                status="rejected",
                error_code="supplier_product_not_found",
                message="Supplier product not found.",
            )

        try:
            body = _parse_json_decimal(response)
        except ValueError:
            body = None

        if status_code in (400, 422):
            return PurchaseResult(
                status="rejected",
                error_code=_classify_business_rejection(body, default_code="supplier_bad_request"),
                message="Supplier rejected purchase request.",
            )

        if status_code == 409:
            classified = _classify_business_rejection(body, default_code="")
            if classified in {"supplier_out_of_stock", "supplier_insufficient_balance"}:
                return PurchaseResult(
                    status="rejected",
                    error_code=classified,
                    message="Supplier rejected purchase request.",
                )
            return PurchaseResult(
                status="unknown",
                error_code="supplier_idempotency_conflict",
                message="Supplier returned an ambiguous conflict.",
            )

        if status_code not in (200, 201):
            return PurchaseResult(
                status="unknown",
                error_code=f"supplier_http_{status_code}",
                message="Supplier returned an unexpected HTTP status.",
            )

        if not isinstance(body, dict):
            return PurchaseResult(
                status="unknown",
                error_code="supplier_invalid_response",
                message="Supplier returned invalid JSON payload.",
            )

        if body.get("success") is False:
            classified = _classify_business_rejection(body, default_code="")
            if classified:
                return PurchaseResult(
                    status="rejected",
                    error_code=classified,
                    message="Supplier rejected purchase request.",
                )
            return PurchaseResult(
                status="unknown",
                error_code="supplier_unsuccessful_response",
                message="Supplier reported an unsuccessful response.",
            )

        order = body.get("order") if isinstance(body.get("order"), dict) else {}
        order_code = _clean_optional_str(
            order.get("orderCode") or order.get("order_code") or body.get("orderCode")
        )
        order_status = _clean_optional_str(order.get("status"))
        fulfillment_status = _clean_optional_str(
            order.get("fulfillmentStatus") or order.get("fulfillment_status")
        )
        bonus_quantity = _parse_nonnegative_int(
            order.get("bonusQuantity") or order.get("bonus_quantity")
        )
        delivered_items = _extract_delivered_accounts(body)
        cost_amount, cost_currency, cost_vnd = self._parse_cost_fields(body.get("payment"))

        if not order_code and not delivered_items:
            return PurchaseResult(
                status="unknown",
                error_code="supplier_invalid_response",
                message="Supplier response is missing order code and delivery.",
            )

        fulfill_lower = (fulfillment_status or "").lower()
        order_lower = (order_status or "").lower()
        delivery_obj = body.get("delivery") if isinstance(body.get("delivery"), dict) else {}
        has_service_receipt = bool(delivery_obj.get("receipt") or delivery_obj.get("confirmed"))
        ptype = (request.product_type or "account").strip().lower()

        if delivered_items and fulfill_lower not in (
            _PENDING_FULFILLMENT_STATES | _TERMINAL_FAILURE_STATES
        ):
            return PurchaseResult(
                status="fulfilled",
                external_order_code=order_code,
                fulfillment_status=fulfillment_status,
                actual_cost_amount=cost_amount,
                actual_cost_currency=cost_currency,
                actual_cost_vnd=cost_vnd,
                delivered_items=delivered_items,
                delivered_quantity=len(delivered_items),
                bonus_quantity=bonus_quantity,
            )

        if fulfill_lower in _COMPLETED_FULFILLMENT_STATES or order_lower in {
            "completed",
            "fulfilled",
        }:
            if delivered_items or has_service_receipt or ptype in _SERVICE_PRODUCT_TYPES:
                delivered_qty = (
                    len(delivered_items)
                    or _parse_nonnegative_int(order.get("quantity"))
                    or request.quantity
                )
                return PurchaseResult(
                    status="fulfilled",
                    external_order_code=order_code,
                    fulfillment_status=fulfillment_status,
                    actual_cost_amount=cost_amount,
                    actual_cost_currency=cost_currency,
                    actual_cost_vnd=cost_vnd,
                    delivered_items=delivered_items,
                    delivered_quantity=delivered_qty,
                    bonus_quantity=bonus_quantity,
                )

        return PurchaseResult(
            status="accepted",
            external_order_code=order_code,
            fulfillment_status=fulfillment_status,
            actual_cost_amount=cost_amount,
            actual_cost_currency=cost_currency,
            actual_cost_vnd=cost_vnd,
            delivered_items=(),
            delivered_quantity=0,
            bonus_quantity=bonus_quantity,
        )

    async def lookup_order(self, order_code: str) -> OrderLookupResult:
        target = str(order_code or "").strip()
        if not target:
            return OrderLookupResult(found=False, error_code="invalid_order_code")

        url = f"{self._base_url}/api/v2/telegram-buyer/orders"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.get(url, headers={"x-buyer-key": self._api_key})
        except httpx.HTTPError:
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_network_error",
            )

        if 300 <= response.status_code < 400:
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_redirect",
            )
        if response.status_code in (401, 403):
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_auth_failed",
            )
        if response.status_code == 429:
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_rate_limited",
            )
        if response.status_code != 200:
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code=f"supplier_http_{response.status_code}",
            )

        try:
            body = _parse_json_decimal(response)
        except ValueError:
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_invalid_response",
            )

        raw_orders: Any = None
        if isinstance(body, dict):
            raw_orders = body.get("orders")
            if raw_orders is None and isinstance(body.get("data"), dict):
                raw_orders = body["data"].get("orders")
            elif raw_orders is None and isinstance(body.get("data"), list):
                raw_orders = body["data"]
        if not isinstance(raw_orders, list):
            return OrderLookupResult(
                found=False,
                external_order_code=target,
                error_code="supplier_invalid_response",
            )

        for item in raw_orders:
            if not isinstance(item, dict):
                continue
            code = _clean_optional_str(item.get("orderCode") or item.get("order_code"))
            if code != target:
                continue
            cost_source = item.get("payment")
            if not isinstance(cost_source, dict) and item.get("amount") is not None:
                cost_source = {
                    "amount": item.get("amount"),
                    "currency": item.get("currency") or "VND",
                }
            cost_amount, cost_currency, cost_vnd = self._parse_cost_fields(cost_source)
            return OrderLookupResult(
                found=True,
                external_order_code=target,
                order_status=_clean_optional_str(item.get("status")),
                fulfillment_status=_clean_optional_str(
                    item.get("fulfillmentStatus") or item.get("fulfillment_status")
                ),
                actual_cost_amount=cost_amount,
                actual_cost_currency=cost_currency,
                actual_cost_vnd=cost_vnd,
            )

        return OrderLookupResult(found=False, external_order_code=target)

    async def list_products(self) -> list[ExternalSupplierProduct]:
        payload = await self._get_json("/api/v2/telegram-buyer/products")
        raw_products: Any = payload.get("products")
        if raw_products is None and isinstance(payload.get("data"), dict):
            raw_products = payload["data"].get("products")
        if not isinstance(raw_products, list):
            raise SupplierError("Supplier products response is missing products list.")

        products: list[ExternalSupplierProduct] = []
        for item in raw_products:
            if not isinstance(item, dict):
                continue
            product_id = str(item.get("productId") or "").strip()[:120]
            name = str(item.get("name") or "").strip()[:120]
            if not product_id or not name:
                continue

            price_obj = item.get("price")
            if not isinstance(price_obj, dict):
                continue
            amount = parse_supplier_number(price_obj.get("amount"))
            if amount is None or amount <= 0:
                continue
            currency = str(price_obj.get("currency") or "VND").strip().upper() or "VND"
            source_price_vnd = self._to_vnd(amount, currency, minimum=1)

            description = str(item.get("description") or "").strip()[:3000]
            product_type = str(item.get("productType") or "account").strip()[:32] or "account"

            avail_obj = item.get("availability")
            stock_quantity: int | None = None
            sold_count: int | None = None
            if isinstance(avail_obj, dict):
                raw_avail = avail_obj.get("available")
                if raw_avail is not None:
                    parsed_avail = parse_supplier_number(raw_avail)
                    if parsed_avail is None:
                        continue
                    stock_quantity = max(0, int(parsed_avail))
                raw_sold = parse_supplier_number(avail_obj.get("sold"))
                if raw_sold is not None:
                    sold_count = max(0, int(raw_sold))

            raw_reqs = item.get("purchaseRequirements")
            purchase_requirements = dict(raw_reqs) if isinstance(raw_reqs, dict) else None

            products.append(
                ExternalSupplierProduct(
                    external_id=product_id,
                    name=name,
                    description=description,
                    product_type=product_type,
                    source_price_vnd=source_price_vnd,
                    stock_quantity=stock_quantity,
                    sold_count=sold_count,
                    purchase_requirements=purchase_requirements,
                )
            )
        return products
