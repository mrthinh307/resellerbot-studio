import math
from typing import Any
from urllib.parse import urlsplit

import httpx

from telebot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    SupplierRateLimitError,
)


def _normalize_base_url(api_url: str) -> str:
    cleaned = api_url.strip().rstrip("/")
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        raise SupplierError("Invalid supplier API URL.", code="invalid_source_url") from None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc or not parts.hostname:
        raise SupplierError("Invalid supplier API URL.", code="invalid_source_url")
    path = parts.path.rstrip("/")
    lowered = path.lower()
    if lowered.endswith("/api/swagger/index.html"):
        path = path[: -len("/api/swagger/index.html")]
    elif lowered.endswith("/api/swagger"):
        path = path[: -len("/api/swagger")]
    return f"{parts.scheme.lower()}://{parts.netloc}{path}"


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            number = float(stripped)
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _parse_retry_after(response: httpx.Response) -> int:
    header = (response.headers.get("Retry-After") or "").strip()
    if header.isascii() and header.isdecimal():
        return max(1, int(header))
    try:
        payload = response.json()
    except ValueError:
        return 12
    if isinstance(payload, dict):
        rate_limit = payload.get("rateLimit")
        if isinstance(rate_limit, dict):
            retry = _parse_number(rate_limit.get("retryAfter"))
            if retry is not None:
                return max(1, int(retry))
    return 12


class CanbosoV2Adapter:
    """Adapter for Canboso Buyer API v2.3.0."""

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        usd_to_vnd_rate: int = 25_000,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._base_url = _normalize_base_url(api_url)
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

        if response.status_code in (401, 403):
            raise SupplierAuthError(
                "Supplier API authentication failed.",
                status_code=response.status_code,
            )
        if response.status_code == 429:
            raise SupplierRateLimitError(
                "Supplier API rate limit exceeded.",
                status_code=429,
                retry_after=_parse_retry_after(response),
            )

        try:
            payload = response.json()
        except ValueError:
            raise SupplierError(
                "Invalid JSON response from supplier API.",
                status_code=response.status_code,
            ) from None

        if response.status_code >= 400:
            raise SupplierError(
                "Supplier API returned an error response.",
                status_code=response.status_code,
            )
        if not isinstance(payload, dict):
            raise SupplierError(
                "Supplier API returned an unexpected payload.",
                status_code=response.status_code,
            )
        if payload.get("success") is False:
            raise SupplierError(
                "Supplier API reported an unsuccessful response.",
                status_code=response.status_code,
            )
        return payload

    def _to_vnd(self, amount: float, currency: str, *, minimum: int = 0) -> int:
        if currency == "USD":
            converted = round(amount * self._usd_to_vnd_rate)
        else:
            converted = round(amount)
        return max(minimum, converted)

    async def fetch_balance(self) -> SupplierBalance:
        payload = await self._get_json("/api/v2/telegram-buyer/balance")
        data = payload
        if "balance" not in data and isinstance(payload.get("data"), dict):
            data = payload["data"]
        raw_balance = _parse_number(data.get("balance"))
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
            amount = _parse_number(price_obj.get("amount"))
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
                    parsed_avail = _parse_number(raw_avail)
                    if parsed_avail is None:
                        continue
                    stock_quantity = max(0, int(parsed_avail))
                raw_sold = _parse_number(avail_obj.get("sold"))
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
