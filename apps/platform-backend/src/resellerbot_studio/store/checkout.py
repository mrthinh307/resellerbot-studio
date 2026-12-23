from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.checkout import (
    CheckoutDraft,
    CheckoutError,
    OrderReceipt,
    answer_requirement,
    cancel_checkout,
    confirm_wallet_purchase,
    generate_order_code,
    set_prompt_message_id,
    set_quantity,
    start_checkout,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope

PURCHASE_SUPPORTED_PROVIDERS: frozenset[str] = frozenset({"canboso_v2"})


class CheckoutService:
    """Service facade for customer checkout sessions and atomic VND wallet purchases."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        *,
        supported_providers: frozenset[str] = PURCHASE_SUPPORTED_PROVIDERS,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self._supported_providers = supported_providers

    async def start_checkout(
        self,
        scope: StoreScope,
        user_id: int,
        *,
        chat_id: int,
        product_id: int,
        language: str,
        usd_to_vnd_rate: int,
        now: datetime | None = None,
    ) -> CheckoutDraft:
        return await start_checkout(
            self._sessions,
            scope,
            user_id,
            chat_id=chat_id,
            product_id=product_id,
            language=language,
            usd_to_vnd_rate=usd_to_vnd_rate,
            supported_providers=self._supported_providers,
            now=now,
        )

    async def set_quantity(
        self,
        scope: StoreScope,
        user_id: int,
        *,
        confirmation_id: str,
        quantity: int,
        quote_version: int,
        usd_to_vnd_rate: int,
        now: datetime | None = None,
    ) -> CheckoutDraft:
        return await set_quantity(
            self._sessions,
            scope,
            user_id,
            confirmation_id=confirmation_id,
            quantity=quantity,
            quote_version=quote_version,
            usd_to_vnd_rate=usd_to_vnd_rate,
            supported_providers=self._supported_providers,
            now=now,
        )

    async def answer_requirement(
        self,
        scope: StoreScope,
        user_id: int,
        *,
        confirmation_id: str,
        field_key: str,
        value: Any,
        quote_version: int,
        now: datetime | None = None,
    ) -> CheckoutDraft:
        return await answer_requirement(
            self._sessions,
            self._cipher,
            scope,
            user_id,
            confirmation_id=confirmation_id,
            field_key=field_key,
            value=value,
            quote_version=quote_version,
            now=now,
        )

    async def cancel_checkout(self, scope: StoreScope, user_id: int, confirmation_id: str) -> bool:
        return await cancel_checkout(self._sessions, scope, user_id, confirmation_id)

    async def set_prompt_message_id(
        self, scope: StoreScope, user_id: int, confirmation_id: str, message_id: int
    ) -> bool:
        return await set_prompt_message_id(
            self._sessions, scope, user_id, confirmation_id, message_id
        )

    async def confirm_wallet_purchase(
        self,
        scope: StoreScope,
        user_id: int,
        *,
        confirmation_id: str,
        usd_to_vnd_rate: int,
        now: datetime | None = None,
    ) -> OrderReceipt:
        return await confirm_wallet_purchase(
            self._sessions,
            self._cipher,
            scope,
            user_id,
            confirmation_id=confirmation_id,
            usd_to_vnd_rate=usd_to_vnd_rate,
            supported_providers=self._supported_providers,
            now=now,
        )


__all__ = [
    "PURCHASE_SUPPORTED_PROVIDERS",
    "CheckoutDraft",
    "CheckoutError",
    "CheckoutService",
    "OrderReceipt",
    "generate_order_code",
]
