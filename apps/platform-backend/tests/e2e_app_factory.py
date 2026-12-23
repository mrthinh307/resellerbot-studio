import re

from fastapi import FastAPI, HTTPException

from resellerbot_studio.admin_api.app import TelegramBotIdentity, create_app
from resellerbot_studio.admin_api.settings import load_admin_settings
from resellerbot_studio.config import load_database_url
from resellerbot_studio.suppliers.base import (
    ExternalSupplierProduct,
    OrderLookupResult,
    PurchaseRequest,
    PurchaseResult,
    SupplierAdapter,
    SupplierBalance,
    SupplierUnsupportedError,
)

_E2E_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{20,}$")


async def _e2e_token_verifier(token: str) -> TelegramBotIdentity:
    cleaned = token.strip()
    if not _E2E_TOKEN_RE.fullmatch(cleaned):
        raise HTTPException(400, detail="invalid_bot_token")
    telegram_bot_id = int(cleaned.split(":", 1)[0])
    return TelegramBotIdentity(telegram_bot_id=telegram_bot_id, username="e2e_verified_bot")


class _E2ESupplierAdapter:
    supports_purchase: bool = True

    def __init__(self, *, with_native_categories: bool = False) -> None:
        self._with_native_categories = with_native_categories
        self._orders: dict[str, PurchaseResult] = {}

    async def fetch_balance(self) -> SupplierBalance:
        return SupplierBalance(balance_vnd=250_000, raw_balance=250_000.0, currency="VND")

    async def test_connection(self) -> SupplierBalance:
        return await self.fetch_balance()

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        existing = self._orders.get(request.idempotency_key)
        if existing is not None:
            return existing
        items = tuple(
            f"e2e-cred-{request.external_product_id}-{idx + 1}@example.test:pass{idx + 1}"
            for idx in range(request.quantity)
        )
        cost_vnd = 15_000 * request.quantity
        if request.external_product_id == "e2e-chatgpt-plus":
            cost_vnd = 180_000 * request.quantity
        result = PurchaseResult(
            status="fulfilled",
            external_order_code=f"E2E-SUP-{request.idempotency_key[:12]}",
            fulfillment_status="delivered",
            actual_cost_amount=str(cost_vnd),
            actual_cost_currency="VND",
            actual_cost_vnd=cost_vnd,
            delivered_items=items,
            delivered_quantity=request.quantity,
        )
        self._orders[request.idempotency_key] = result
        return result

    async def lookup_order(
        self,
        *,
        external_order_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> OrderLookupResult:
        result = self._orders.get(idempotency_key or "")
        if result is None and external_order_code:
            for item in self._orders.values():
                if item.external_order_code == external_order_code:
                    result = item
                    break
        if result is None:
            return OrderLookupResult(found=False)
        return OrderLookupResult(
            found=True,
            external_order_code=result.external_order_code,
            order_status="completed",
            fulfillment_status=result.fulfillment_status,
            actual_cost_amount=result.actual_cost_amount,
            actual_cost_currency=result.actual_cost_currency,
            actual_cost_vnd=result.actual_cost_vnd,
        )

    async def list_products(self) -> list[ExternalSupplierProduct]:
        return [
            ExternalSupplierProduct(
                external_id="e2e-gmail-random",
                name="Gmail Random 2010-2016",
                description="Aged Gmail account ready for instant delivery.",
                product_type="account",
                source_price_vnd=15_000,
                stock_quantity=25,
                sold_count=120,
                purchase_requirements=None,
                category_name="📧 Gmail" if self._with_native_categories else None,
            ),
            ExternalSupplierProduct(
                external_id="e2e-chatgpt-plus",
                name="ChatGPT Plus Account",
                description="1-month ChatGPT Plus subscription account.",
                product_type="account",
                source_price_vnd=180_000,
                stock_quantity=15,
                sold_count=42,
                purchase_requirements={"fields": ["email"]},
                category_name="🤖 AI Tools › ChatGPT" if self._with_native_categories else None,
            ),
        ]


def _e2e_supplier_adapter_factory(
    provider_type: str, api_url: str, api_key: str
) -> SupplierAdapter:
    if provider_type == "canboso_v2":
        return _E2ESupplierAdapter(with_native_categories=False)
    if provider_type == "internal_source_v1":
        return _E2ESupplierAdapter(with_native_categories=True)
    raise SupplierUnsupportedError(f"Unsupported supplier provider: {provider_type}")


def create_e2e_app() -> FastAPI:
    return create_app(
        load_admin_settings(),
        load_database_url(),
        token_verifier=_e2e_token_verifier,
        supplier_adapter_factory=_e2e_supplier_adapter_factory,
    )
