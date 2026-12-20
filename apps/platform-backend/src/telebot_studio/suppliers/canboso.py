from typing import Any

import httpx

from telebot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    normalize_supplier_base_url,
    parse_supplier_number,
    to_vnd_amount,
    validate_supplier_json_response,
)

_CANBOSO_STRIP_SUFFIXES = ("/api/swagger/index.html", "/api/swagger")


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
