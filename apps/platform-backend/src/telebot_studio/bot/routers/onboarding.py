from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from telebot_studio.bot.keyboards import language_keyboard, main_menu_keyboard, quick_menu_keyboard
from telebot_studio.bot.localization import (
    inline_menu_text,
    invalid_language_text,
    language_prompt,
    main_menu_text,
)
from telebot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


async def handle_start(
    message: Message, users: LanguagePreferences, command: CommandObject
) -> None:
    language = await users.get_language(message.from_user.id)
    if language is not None and language in SUPPORTED_LANGUAGES:
        if command.command == "menu":
            await message.answer(
                inline_menu_text(language), reply_markup=main_menu_keyboard(language)
            )
        else:
            await message.answer(
                main_menu_text(language), reply_markup=quick_menu_keyboard(language)
            )
        return

    await message.answer(language_prompt(), reply_markup=language_keyboard())


async def handle_language(message: Message) -> None:
    await message.answer(language_prompt(), reply_markup=language_keyboard())


async def handle_language_selection(callback: CallbackQuery, users: LanguagePreferences) -> None:
    language = (callback.data or "").removeprefix("language:")
    if language not in SUPPORTED_LANGUAGES:
        current_language = await users.get_language(callback.from_user.id)
        alert_language = current_language if current_language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(invalid_language_text(alert_language), show_alert=True)
        return

    await callback.answer()
    message = callback.message
    if isinstance(message, Message):
        try:
            await message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest as error:
            if "message is not modified" not in error.message.lower():
                raise
            return

    await users.set_language(callback.from_user.id, language)
    if isinstance(message, Message):
        await message.answer(main_menu_text(language), reply_markup=quick_menu_keyboard(language))


def create_onboarding_router() -> Router:
    router = Router(name="onboarding")
    router.message.register(
        handle_start,
        Command("start", "menu"),
        F.chat.type == ChatType.PRIVATE,
    )
    router.message.register(
        handle_language,
        Command("language"),
        F.chat.type == ChatType.PRIVATE,
    )
    router.callback_query.register(
        handle_language_selection,
        F.data.startswith("language:"),
        F.message.chat.type == ChatType.PRIVATE,
    )
    return router
