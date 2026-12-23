from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BannerFileIdCache, BotContext
from resellerbot_studio.bot.keyboards import (
    language_keyboard,
    link_keyboard,
    main_menu_keyboard,
    menu_callback,
    menu_page_keyboard,
    menu_url,
)
from resellerbot_studio.bot.localization import (
    API_DISABLED_TEXT,
    CHANGE_LANGUAGE_TEXT,
    COMMAND_DISABLED_TEXT,
    INVALID_MENU,
    MENU_LABELS,
    MENU_PAGES,
    STORE_DISABLED_TEXT,
    inline_menu_text,
    language_prompt,
    profile_text,
    support_page_text,
)
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.bot.routers.catalog import catalog_entry
from resellerbot_studio.bot.routers.onboarding import send_welcome
from resellerbot_studio.bot.routers.orders import orders_list_screen
from resellerbot_studio.bot.routers.wallet import wallet_home_screen
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.menu.actions import COMMAND_ACTIONS
from resellerbot_studio.menu.schemas import MenuAction
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


def _disabled_action(action: str, language: str, ctx: BotContext) -> str | None:
    if ctx.allows_action(action):
        return None
    if action == "store.api" and not ctx.show_api_key_button:
        return API_DISABLED_TEXT[language]
    if action.startswith("store."):
        return STORE_DISABLED_TEXT[language]
    return INVALID_MENU[language]


async def handle_menu_selection(
    callback: CallbackQuery,
    users: LanguagePreferences,
    bot_context: BotContext,
    catalog: CatalogRepository,
    banner_cache: BannerFileIdCache | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    user = callback.from_user
    language = await users.get_language(user.id)
    if language not in SUPPORTED_LANGUAGES:
        await callback.answer()
        await edit_screen(callback, language_prompt(bot_context), language_keyboard())
        return

    if callback.data == "menu:home":
        await callback.answer()
        inline = main_menu_keyboard(language, bot_context)
        if inline:
            await edit_screen(callback, inline_menu_text(language, bot_context), inline)
        elif isinstance(callback.message, Message):
            await send_welcome(callback.message, user, users, language, bot_context, banner_cache)
        return

    if bot_context.menu_version == 0:
        # Preserve the original disabled-feature alerts on pre-builder messages.
        legacy = {
            "menu:shop": "store.catalog",
            "menu:wallet": "store.wallet",
            "menu:orders": "store.orders",
            "menu:api": "store.api",
        }
        action_type = legacy.get(callback.data)
        if (
            action_type
            and not (action_type == "store.wallet" and session_factory is not None)
            and (disabled := _disabled_action(action_type, language, bot_context))
        ):
            await callback.answer(disabled, show_alert=True)
            return

    for row in bot_context.menu_rows(inline=True):
        for button in row:
            if menu_callback(button, bot_context) != callback.data or menu_url(button, bot_context):
                continue
            await _open_action(
                callback,
                button.action,
                language,
                bot_context,
                catalog,
                session_factory=session_factory,
                store_scope=store_scope,
            )
            return
    await callback.answer(INVALID_MENU[language], show_alert=True)


async def handle_menu_shortcut(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    catalog: CatalogRepository,
    command: CommandObject | None = None,
    banner_cache: BannerFileIdCache | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    user = message.from_user
    if user is None:
        return

    language = await users.get_language(user.id)
    if command and not bot_context.command_enabled(command.command):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await message.answer(COMMAND_DISABLED_TEXT[resolved])
        return
    if language not in SUPPORTED_LANGUAGES:
        if command or any(
            message.text in (button.label.en, button.label.vi)
            for row in bot_context.menu_rows(inline=False)
            for button in row
        ):
            await message.answer(language_prompt(bot_context), reply_markup=language_keyboard())
        return

    if command:
        action_type = COMMAND_ACTIONS[command.command]
        if not (action_type == "store.wallet" and session_factory is not None):
            if disabled := _disabled_action(action_type, language, bot_context):
                await message.answer(disabled)
                return
        await _open_action(
            message,
            MenuAction(type=action_type),
            language,
            bot_context,
            catalog,
            session_factory=session_factory,
            store_scope=store_scope,
        )
        return

    # Telegram reply buttons carry only text. An old label may now mean a different action.
    if (
        bot_context.menu_version
        and await users.get_menu_version(user.id) != bot_context.menu_version
    ):
        await send_welcome(message, user, users, language, bot_context, banner_cache)
        return

    for row in bot_context.menu_rows(inline=False):
        for button in row:
            if getattr(button.label, language) != message.text:
                continue
            if url := menu_url(button, bot_context):
                await message.answer(
                    message.text, reply_markup=link_keyboard(message.text, url), parse_mode=None
                )
            else:
                await _open_action(
                    message,
                    button.action,
                    language,
                    bot_context,
                    catalog,
                    session_factory=session_factory,
                    store_scope=store_scope,
                )
            return


async def _open_action(
    event: Message | CallbackQuery,
    action: MenuAction,
    language: str,
    ctx: BotContext,
    catalog: CatalogRepository,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    callback = event if isinstance(event, CallbackQuery) else None
    message = callback.message if callback else event
    if callback:
        await callback.answer()
    if not isinstance(message, Message):
        return

    if action.type in {"store.catalog", "store.category"}:
        screen = await catalog_entry(
            catalog, language, action.category_id, ctx, session_factory=session_factory
        )
        if screen:
            await message.answer(screen[0], reply_markup=screen[1])
        else:
            await message.answer(INVALID_MENU[language])
        return

    if action.type == "store.wallet" and session_factory is not None and store_scope is not None:
        screen = await wallet_home_screen(
            session_factory, store_scope, event.from_user.id, language, ctx
        )
        if callback:
            await edit_screen(callback, *screen)
        else:
            await message.answer(screen[0], reply_markup=screen[1], parse_mode=None)
        return

    if action.type == "store.orders" and session_factory is not None and store_scope is not None:
        screen = await orders_list_screen(
            session_factory, store_scope, event.from_user.id, language, ctx, page=0
        )
        if callback:
            await edit_screen(callback, *screen)
        else:
            await message.answer(screen[0], reply_markup=screen[1], parse_mode=None)
        return

    if action.type == "core.message" and action.content:
        await message.answer(getattr(action.content, language), parse_mode=None)
        return

    destination = action.type.split(".")[1]
    screen = menu_screen(destination, language, event.from_user, ctx)
    if screen:
        if callback:
            await edit_screen(callback, *screen)
        else:
            await message.answer(screen[0], reply_markup=screen[1])


def menu_screen(
    destination: str, language: str, user: User, bot_context: BotContext
) -> tuple[str, InlineKeyboardMarkup] | None:
    if destination == "language":
        return CHANGE_LANGUAGE_TEXT[language], language_keyboard(back_language=language)
    if destination == "profile":
        body = profile_text(language, user.full_name, user.username)
    elif destination in {"support", "warranty"}:
        body = support_page_text(language, bot_context, destination)
    elif destination in MENU_PAGES[language]:
        body = MENU_PAGES[language][destination]
    else:
        return None

    title = MENU_LABELS[language][destination]
    return f"{title}\n\n{body}", menu_page_keyboard(language, destination, bot_context)


def create_menu_router() -> Router:
    router = Router(name="menu")
    private = F.chat.type == ChatType.PRIVATE
    router.message.register(handle_menu_shortcut, Command(*COMMAND_ACTIONS), private)
    router.message.register(handle_menu_shortcut, F.text, ~F.text.startswith("/"), private)
    router.callback_query.register(
        handle_menu_selection,
        F.data.startswith("menu:") | F.data.startswith("mb:"),
        F.message.chat.type == ChatType.PRIVATE,
    )
    return router
