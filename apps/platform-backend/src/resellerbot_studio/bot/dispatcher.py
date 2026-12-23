from asyncio import Lock
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.base import BaseEventIsolation, StorageKey
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import (
    BannerFileIdCache,
    BotContext,
    BotContextProvider,
    StaticBotContextLoader,
)
from resellerbot_studio.bot.middlewares import BotContextMiddleware, ChannelGateMiddleware
from resellerbot_studio.bot.routers.admin import create_admin_router
from resellerbot_studio.bot.routers.catalog import create_catalog_router
from resellerbot_studio.bot.routers.checkout import create_checkout_router
from resellerbot_studio.bot.routers.menu import create_menu_router
from resellerbot_studio.bot.routers.onboarding import create_onboarding_router
from resellerbot_studio.bot.routers.orders import create_orders_router
from resellerbot_studio.bot.routers.wallet import create_wallet_router
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.user_language import LanguagePreferences


class OwnerEventIsolation(BaseEventIsolation):
    def __init__(self, max_locks: int = 1024) -> None:
        self._locks: dict[tuple[int, int], tuple[Lock, int]] = {}
        self._max_locks = max(1, max_locks)

    @asynccontextmanager
    async def lock(self, key: StorageKey) -> AsyncIterator[None]:
        if key.user_id is None or key.user_id != key.chat_id:
            yield
            return

        bucket = (key.bot_id, key.user_id)
        lock, waiters = self._locks.get(bucket, (None, 0))
        if lock is None:
            if len(self._locks) >= self._max_locks:
                for idle_key in [k for k, (_, count) in self._locks.items() if count == 0]:
                    del self._locks[idle_key]
                    if len(self._locks) < self._max_locks:
                        break
            lock = Lock()
        self._locks[bucket] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            current_lock, current_waiters = self._locks[bucket]
            if current_waiters <= 1:
                self._locks.pop(bucket, None)
            else:
                self._locks[bucket] = (current_lock, current_waiters - 1)

    async def close(self) -> None:
        self._locks.clear()


def create_dispatcher(
    users: LanguagePreferences | None = None,
    catalog: CatalogRepository | None = None,
    *,
    owner_telegram_id: int | None = None,
    bot_context: BotContext | None = None,
    context_loader: BotContextProvider | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
    bot_id_resolver: Callable[[Bot], int | None] | None = None,
    banner_cache: BannerFileIdCache | None = None,
) -> Dispatcher:
    if context_loader is None:
        resolved_context = bot_context or BotContext(bot_id=1, owner_telegram_id=owner_telegram_id)
        context_loader = StaticBotContextLoader(resolved_context)
        default_bot_id = resolved_context.bot_id
    else:
        default_bot_id = bot_context.bot_id if bot_context is not None else 1

    resolved_cache = banner_cache if banner_cache is not None else BannerFileIdCache()
    dispatcher = Dispatcher(events_isolation=OwnerEventIsolation())
    context_middleware = BotContextMiddleware(
        context_loader,
        session_factory=session_factory,
        cipher=cipher,
        bot_id_resolver=bot_id_resolver,
        default_bot_id=default_bot_id,
        banner_cache=resolved_cache,
        users_override=users,
        catalog_override=catalog,
    )
    gate_middleware = ChannelGateMiddleware()
    dispatcher.message.outer_middleware(context_middleware)
    dispatcher.callback_query.outer_middleware(context_middleware)
    dispatcher.message.outer_middleware(gate_middleware)
    dispatcher.callback_query.outer_middleware(gate_middleware)
    dispatcher.include_routers(
        create_admin_router(),
        create_checkout_router(),
        create_wallet_router(),
        create_orders_router(),
        create_onboarding_router(),
        create_catalog_router(),
        create_menu_router(),
    )
    return dispatcher
