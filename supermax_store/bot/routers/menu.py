from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery

from supermax_store.bot.keyboards import language_keyboard, main_menu_keyboard, menu_page_keyboard
from supermax_store.bot.localization import (
    CHANGE_LANGUAGE_TEXT,
    INVALID_MENU,
    MENU_LABELS,
    MENU_PAGES,
    language_prompt,
    main_menu_text,
)
from supermax_store.bot.messages import edit_screen
from supermax_store.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


async def handle_menu_selection(callback: CallbackQuery, users: LanguagePreferences) -> None:
    destination = (callback.data or "").removeprefix("menu:")
    language = await users.get_language(callback.from_user.id)

    if language is None or language not in SUPPORTED_LANGUAGES:
        await callback.answer()
        await edit_screen(callback, language_prompt(), language_keyboard())
        return

    if destination == "home":
        text = main_menu_text(language)
        keyboard = main_menu_keyboard(language)
    elif destination == "language":
        text = CHANGE_LANGUAGE_TEXT[language]
        keyboard = language_keyboard(back_language=language)
    elif destination in MENU_PAGES[language]:
        text = f"{MENU_LABELS[language][destination]}\n\n{MENU_PAGES[language][destination]}"
        keyboard = menu_page_keyboard(language, destination)
    else:
        await callback.answer(INVALID_MENU[language], show_alert=True)
        return

    await callback.answer()
    await edit_screen(callback, text, keyboard)


def create_menu_router() -> Router:
    router = Router(name="menu")
    router.callback_query.register(
        handle_menu_selection,
        F.data.startswith("menu:"),
        F.message.chat.type == ChatType.PRIVATE,
    )
    return router
