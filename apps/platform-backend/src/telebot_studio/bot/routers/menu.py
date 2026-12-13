from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, User

from telebot_studio.bot.commands import SHORTCUT_COMMANDS
from telebot_studio.bot.context import BotContext
from telebot_studio.bot.keyboards import (
    PRODUCT_SHORTCUT_LABELS,
    QUICK_MENU_DESTINATIONS,
    language_keyboard,
    main_menu_keyboard,
    menu_page_keyboard,
)
from telebot_studio.bot.localization import (
    API_DISABLED_TEXT,
    CHANGE_LANGUAGE_TEXT,
    INVALID_MENU,
    MENU_LABELS,
    MENU_PAGES,
    STORE_DISABLED_TEXT,
    inline_menu_text,
    language_prompt,
    profile_text,
    support_page_text,
)
from telebot_studio.bot.messages import edit_screen
from telebot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


def _disabled_destination_message(
    destination: str, language: str, bot_context: BotContext
) -> str | None:
    if destination == "api" and not bot_context.show_api_key_button:
        return API_DISABLED_TEXT[language]
    if destination in {"wallet", "orders"} and not bot_context.has_module("store"):
        return STORE_DISABLED_TEXT[language]
    return None


async def handle_menu_selection(
    callback: CallbackQuery, users: LanguagePreferences, bot_context: BotContext
) -> None:
    destination = (callback.data or "").removeprefix("menu:")
    language = await users.get_language(callback.from_user.id)

    if language is None or language not in SUPPORTED_LANGUAGES:
        await callback.answer()
        await edit_screen(callback, language_prompt(bot_context), language_keyboard())
        return

    disabled = _disabled_destination_message(destination, language, bot_context)
    if disabled is not None:
        await callback.answer(disabled, show_alert=True)
        return

    screen = menu_screen(destination, language, callback.from_user, bot_context)
    if screen is None:
        await callback.answer(INVALID_MENU[language], show_alert=True)
        return

    await callback.answer()
    await edit_screen(callback, *screen)


async def handle_menu_shortcut(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    command: CommandObject | None = None,
) -> None:
    if message.from_user is None:
        return

    language = await users.get_language(message.from_user.id)
    if language is None or language not in SUPPORTED_LANGUAGES:
        await message.answer(language_prompt(bot_context), reply_markup=language_keyboard())
        return

    if command is not None:
        destination = SHORTCUT_COMMANDS[command.command]
    else:
        destination = QUICK_MENU_DESTINATIONS[message.text or ""]

    disabled = _disabled_destination_message(destination, language, bot_context)
    if disabled is not None:
        await message.answer(disabled)
        return

    screen = menu_screen(destination, language, message.from_user, bot_context)
    if screen is not None:
        text, keyboard = screen
        await message.answer(text, reply_markup=keyboard)


def menu_screen(
    destination: str, language: str, user: User, bot_context: BotContext
) -> tuple[str, InlineKeyboardMarkup] | None:
    if destination == "home":
        return inline_menu_text(language, bot_context), main_menu_keyboard(language, bot_context)
    if destination == "language":
        return CHANGE_LANGUAGE_TEXT[language], language_keyboard(back_language=language)
    if _disabled_destination_message(destination, language, bot_context) is not None:
        return None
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
    router.message.register(
        handle_menu_shortcut, Command(*SHORTCUT_COMMANDS), F.chat.type == ChatType.PRIVATE
    )
    router.message.register(
        handle_menu_shortcut,
        F.text.in_(QUICK_MENU_DESTINATIONS.keys() - PRODUCT_SHORTCUT_LABELS),
        F.chat.type == ChatType.PRIVATE,
    )
    router.callback_query.register(
        handle_menu_selection,
        F.data.startswith("menu:"),
        F.data != "menu:shop",
        F.message.chat.type == ChatType.PRIVATE,
    )
    return router
