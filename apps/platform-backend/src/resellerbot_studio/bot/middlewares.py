import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BannerFileIdCache, BotContext, BotContextProvider
from resellerbot_studio.bot.keyboards import channel_gate_keyboard
from resellerbot_studio.bot.localization import channel_gate_text
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

logger = logging.getLogger(__name__)
_ALLOWED_MEMBER_STATUSES = frozenset(
    {
        ChatMemberStatus.CREATOR,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.MEMBER,
    }
)


class BotContextMiddleware(BaseMiddleware):
    def __init__(
        self,
        context_loader: BotContextProvider,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        cipher: SecretCipher | None = None,
        bot_id_resolver: Callable[[Bot], int | None] | None = None,
        default_bot_id: int = 1,
        banner_cache: BannerFileIdCache | None = None,
        users_override: LanguagePreferences | None = None,
        catalog_override: CatalogRepository | None = None,
    ) -> None:
        self._context_loader = context_loader
        self._session_factory = session_factory
        self._cipher = cipher
        self._bot_id_resolver = bot_id_resolver
        self._default_bot_id = default_bot_id
        self._banner_cache = banner_cache
        self._users_override = users_override
        self._catalog_override = catalog_override

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        bot_id = data.get("bot_id")
        if bot_id is None and self._bot_id_resolver is not None:
            bot = data.get("bot")
            if bot is not None:
                bot_id = self._bot_id_resolver(bot)
        if bot_id is None:
            bot_id = self._default_bot_id

        ctx = await self._context_loader.load_bot_context(bot_id)
        if ctx is None or ctx.status != "active":
            return None

        data["bot_id"] = ctx.bot_id
        data["bot_context"] = ctx
        data["banner_cache"] = self._banner_cache
        if self._users_override is not None:
            data["users"] = self._users_override
        elif self._session_factory is not None:
            data["users"] = UserRepository(self._session_factory, bot_id=ctx.bot_id)
        if self._catalog_override is not None:
            data["catalog"] = self._catalog_override
        elif self._session_factory is not None:
            data["catalog"] = CatalogRepository(self._session_factory, bot_id=ctx.bot_id)
        if self._session_factory is not None:
            data["session_factory"] = self._session_factory
            if self._cipher is not None:
                data["cipher"] = self._cipher
            from_user = getattr(event, "from_user", None)
            if (
                from_user is not None
                and isinstance(from_user.id, int)
                and not isinstance(from_user.id, bool)
                and from_user.id > 0
                and ctx.bot_id > 0
                and ctx.tenant_id > 0
            ):
                data["store_scope"] = StoreScope(
                    bot_id=ctx.bot_id,
                    tenant_id=ctx.tenant_id,
                    actor_kind="customer",
                    actor_id=str(from_user.id),
                )
        return await handler(event, data)


async def is_channel_member(bot: Bot, target: int | str, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=target, user_id=user_id)
    except (TelegramBadRequest, TelegramForbiddenError) as error:
        logger.warning(
            "Channel membership check failed for target %r (%s)",
            target,
            type(error).__name__,
        )
        return True
    if member.status in _ALLOWED_MEMBER_STATUSES:
        return True
    return member.status == ChatMemberStatus.RESTRICTED and bool(
        getattr(member, "is_member", False)
    )


class ChannelGateMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            chat = event.chat
            from_user = event.from_user
        elif isinstance(event, CallbackQuery):
            chat = event.message.chat if isinstance(event.message, Message) else None
            from_user = event.from_user
        else:
            return await handler(event, data)

        if chat is None or chat.type != ChatType.PRIVATE:
            return await handler(event, data)

        ctx: BotContext | None = data.get("bot_context")
        if ctx is None or not ctx.require_channel_join or ctx.channel_gate_target is None:
            return await handler(event, data)
        if from_user is None or from_user.id == ctx.owner_telegram_id:
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == "gate:check":
            return await handler(event, data)

        bot: Bot | None = data.get("bot")
        if bot is None:
            return await handler(event, data)

        if await is_channel_member(bot, ctx.channel_gate_target, from_user.id):
            return await handler(event, data)

        users: LanguagePreferences | None = data.get("users")
        language = await users.get_language(from_user.id) if users is not None else None
        if language not in SUPPORTED_LANGUAGES:
            language = None

        text = channel_gate_text(language, ctx)
        keyboard = channel_gate_keyboard(language, ctx)
        if isinstance(event, CallbackQuery):
            await event.answer()
            await edit_screen(event, text, keyboard)
        else:
            await event.answer(text, reply_markup=keyboard)
        return None
