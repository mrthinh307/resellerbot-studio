from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from supermax_store.bot.keyboards import language_keyboard, main_menu_keyboard
from supermax_store.bot.localization import (
    invalid_language_text,
    language_prompt,
    main_menu_text,
)
from supermax_store.bot.messages import edit_screen
from supermax_store.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


async def handle_start(message: Message, users: LanguagePreferences) -> None:
    language = await users.get_language(message.from_user.id)
    if language is not None and language in SUPPORTED_LANGUAGES:
        await message.answer(main_menu_text(language), reply_markup=main_menu_keyboard(language))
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

    await users.set_language(callback.from_user.id, language)
    await callback.answer()
    await edit_screen(callback, main_menu_text(language), main_menu_keyboard(language))


def create_onboarding_router() -> Router:
    router = Router(name="onboarding")
    router.message.register(
        handle_start,
        CommandStart(),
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
