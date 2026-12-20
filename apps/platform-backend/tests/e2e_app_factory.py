import re

from fastapi import FastAPI, HTTPException

from telebot_studio.admin_api.app import TelegramBotIdentity, create_app
from telebot_studio.admin_api.settings import load_admin_settings
from telebot_studio.config import load_database_url
from telebot_studio.suppliers.base import (
    ExternalSupplierProduct,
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
    def __init__(self, *, with_native_categories: bool = False) -> None:
        self._with_native_categories = with_native_categories

    async def fetch_balance(self) -> SupplierBalance:
        return SupplierBalance(balance_vnd=250_000, raw_balance=250_000.0, currency="VND")

    async def test_connection(self) -> SupplierBalance:
        return await self.fetch_balance()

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
