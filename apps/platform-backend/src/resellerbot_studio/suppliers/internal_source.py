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
    SupplierUnsupportedError,
    normalize_supplier_base_url,
    parse_supplier_number,
    to_vnd_amount,
    validate_supplier_json_response,
)

_INTERNAL_SOURCE_STRIP_SUFFIXES = (
    "/api/docs-json",
    "/api/docs",
    "/internal-source/v1",
)


def _extract_category_info(
    item: dict[str, Any],
    categories_by_id: dict[str, dict[str, Any]],
) -> tuple[str | None, tuple[str, ...], str | None]:
    raw_cat_id = item.get("categoryId")
    cat_obj = categories_by_id.get(str(raw_cat_id)) if raw_cat_id is not None else None
    if cat_obj is None and isinstance(item.get("category"), dict):
        cat_obj = item["category"]

    raw_icon = (
        (cat_obj.get("icon") if cat_obj is not None else None) or item.get("categoryIcon") or ""
    )
    category_icon = str(raw_icon).strip()[:32] or None

    raw_path = item.get("categoryPath")
    if raw_path is None and cat_obj is not None:
        raw_path = cat_obj.get("path")

    path_parts: list[str] = []
    if isinstance(raw_path, (list, tuple)):
        path_parts = [str(segment).strip() for segment in raw_path if str(segment).strip()]
    elif isinstance(raw_path, str) and raw_path.strip():
        path_parts = [raw_path.strip()]

    if not path_parts:
        parent_name = str(
            item.get("parentCategoryName")
            or (cat_obj.get("parentName") if cat_obj is not None else None)
            or ""
        ).strip()
        single_name = str(
            item.get("categoryName")
            or (item.get("category") if isinstance(item.get("category"), str) else None)
            or (cat_obj.get("name") if cat_obj is not None else None)
            or ""
        ).strip()
        if parent_name and single_name and parent_name != single_name:
            path_parts = [parent_name, single_name]
        elif single_name:
            path_parts = [single_name]

    category_path = tuple(path_parts)
    if not category_path:
        return None, (), category_icon

    base_name = " › ".join(category_path) if len(category_path) > 1 else category_path[0]
    if category_icon and not base_name.startswith(category_icon):
        full_name = f"{category_icon} {base_name}"
    else:
        full_name = base_name
    category_name = full_name.strip()[:120] or None
    return category_name, category_path, category_icon


def _extract_purchase_requirements(item: dict[str, Any]) -> dict[str, Any] | None:
    raw_reqs = item.get("purchaseRequirements")
    if isinstance(raw_reqs, dict):
        return dict(raw_reqs)

    has_upgrade = "isUpgradeAccount" in item and item.get("isUpgradeAccount") is not None
    has_email = "requiresCustomerEmail" in item and item.get("requiresCustomerEmail") is not None
    if not (has_upgrade or has_email):
        return None

    is_upgrade = bool(item.get("isUpgradeAccount"))
    requires_email = bool(item.get("requiresCustomerEmail"))
    if not (is_upgrade or requires_email):
        return None

    reqs: dict[str, Any] = {
        "is_upgrade_account": is_upgrade,
        "requires_customer_email": requires_email,
    }
    if requires_email:
        reqs["fields"] = ["email"]
    return reqs


class InternalSourceV1Adapter:
    """Adapter for Internal Source v1 supplier API (X-Source-Api-Key auth)."""

    supports_purchase: bool = False

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        usd_to_vnd_rate: int = 25_000,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._base_url = normalize_supplier_base_url(
            api_url, strip_suffixes=_INTERNAL_SOURCE_STRIP_SUFFIXES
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
                response = await client.get(url, headers={"X-Source-Api-Key": self._api_key})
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
        payload = await self._get_json("/internal-source/v1/balance")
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

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        del request
        raise SupplierUnsupportedError(
            "Purchase contract not yet verified for internal_source_v1.",
            code="supplier_purchase_unsupported",
        )

    async def lookup_order(self, order_code: str) -> OrderLookupResult:
        del order_code
        raise SupplierUnsupportedError(
            "Order lookup contract not yet verified for internal_source_v1.",
            code="supplier_purchase_unsupported",
        )

    async def list_products(self) -> list[ExternalSupplierProduct]:
        payload = await self._get_json("/internal-source/v1/catalog")
        data = payload
        if "products" not in data and isinstance(payload.get("data"), dict):
            data = payload["data"]

        raw_categories = data.get("categories")
        categories_by_id: dict[str, dict[str, Any]] = {}
        if isinstance(raw_categories, list):
            for category in raw_categories:
                if isinstance(category, dict) and category.get("id") is not None:
                    categories_by_id[str(category["id"])] = category

        raw_products = data.get("products")
        if not isinstance(raw_products, list):
            raise SupplierError("Supplier catalog response is missing products list.")

        products: list[ExternalSupplierProduct] = []
        for item in raw_products:
            if not isinstance(item, dict):
                continue
            product_id = str(item.get("id") or item.get("productId") or "").strip()[:120]
            name = str(item.get("name") or "").strip()[:120]
            if not product_id or not name:
                continue

            raw_price = item.get("price")
            if isinstance(raw_price, dict):
                amount = parse_supplier_number(raw_price.get("amount"))
                currency = (
                    str(raw_price.get("currency") or item.get("currency") or "VND").strip().upper()
                    or "VND"
                )
            else:
                amount = parse_supplier_number(raw_price)
                currency = str(item.get("currency") or "VND").strip().upper() or "VND"
            if amount is None or amount <= 0:
                continue
            source_price_vnd = self._to_vnd(amount, currency, minimum=1)

            description = str(item.get("description") or "").strip()[:3000]
            is_upgrade = bool(item.get("isUpgradeAccount"))
            default_type = "upgrade_account" if is_upgrade else "account"
            product_type = str(item.get("productType") or default_type).strip()[:32] or default_type

            stock_quantity: int | None = None
            raw_avail = item.get("available")
            if raw_avail is not None:
                parsed_avail = parse_supplier_number(raw_avail)
                if parsed_avail is None:
                    continue
                stock_quantity = max(0, int(parsed_avail))

            raw_sold = item.get("sold") if item.get("sold") is not None else item.get("soldCount")
            parsed_sold = parse_supplier_number(raw_sold)
            sold_count = max(0, int(parsed_sold)) if parsed_sold is not None else None

            raw_position = (
                item.get("position") if item.get("position") is not None else item.get("sortOrder")
            )
            parsed_position = parse_supplier_number(raw_position)
            sort_order = max(0, int(parsed_position)) if parsed_position is not None else 0

            category_name, category_path, category_icon = _extract_category_info(
                item, categories_by_id
            )
            purchase_requirements = _extract_purchase_requirements(item)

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
                    category_name=category_name,
                    category_path=category_path,
                    category_icon=category_icon,
                    sort_order=sort_order,
                )
            )
        return products
