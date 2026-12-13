from asyncio import Lock
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram import Dispatcher
from aiogram.fsm.storage.base import BaseEventIsolation, StorageKey

from telebot_studio.bot.routers.admin import create_admin_router
from telebot_studio.bot.routers.catalog import create_catalog_router
from telebot_studio.bot.routers.menu import create_menu_router
from telebot_studio.bot.routers.onboarding import create_onboarding_router
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.user_language import LanguagePreferences


class OwnerEventIsolation(BaseEventIsolation):
    def __init__(self, owner_telegram_id: int) -> None:
        self._owner_id = owner_telegram_id
        self._lock = Lock()

    @asynccontextmanager
    async def lock(self, key: StorageKey) -> AsyncIterator[None]:
        if key.user_id == key.chat_id == self._owner_id:
            async with self._lock:
                yield
        else:
            yield

    async def close(self) -> None:
        pass


def create_dispatcher(
    users: LanguagePreferences, catalog: CatalogRepository, *, owner_telegram_id: int | None = None
) -> Dispatcher:
    dispatcher = Dispatcher(
        users=users,
        catalog=catalog,
        events_isolation=(
            OwnerEventIsolation(owner_telegram_id) if owner_telegram_id is not None else None
        ),
    )
    if owner_telegram_id is not None:
        dispatcher.include_router(create_admin_router(owner_telegram_id))
    dispatcher.include_routers(
        create_onboarding_router(), create_catalog_router(), create_menu_router()
    )
    return dispatcher
