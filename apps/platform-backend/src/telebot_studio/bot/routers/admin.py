import logging
from dataclasses import dataclass, replace
from secrets import token_hex

from aiogram import F, Router
from aiogram.enums import ChatType, MessageEntityType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ForceReply, Message
from sqlalchemy.exc import SQLAlchemyError

from telebot_studio.bot.context import BotContext
from telebot_studio.bot.keyboards import (
    AdminAction,
    AdminButton,
    admin_category_keyboard,
    admin_category_list_keyboard,
    admin_confirmation_keyboard,
    admin_home_keyboard,
)
from telebot_studio.bot.localization import ADMIN_TEXT
from telebot_studio.bot.messages import edit_screen
from telebot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    category_name,
    category_sort_order,
)
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.db.models import CatalogCategory
from telebot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

logger = logging.getLogger(__name__)
PAGE_SIZE = 8
OPERATIONS = {
    AdminAction.ADD: CategoryOperation.CREATE,
    AdminAction.RENAME: CategoryOperation.RENAME,
    AdminAction.REORDER: CategoryOperation.REORDER,
    AdminAction.PUBLISH: CategoryOperation.PUBLISH,
    AdminAction.HIDE: CategoryOperation.HIDE,
}


@dataclass(frozen=True)
class Draft:
    change: CategoryChange
    page: int
    prompt: str = ""
    prompt_id: int | None = None
    token: str = ""


async def _language(users: LanguagePreferences, user_id: int) -> str:
    language = await users.get_language(user_id)
    return language if language in SUPPORTED_LANGUAGES else "en"


async def _show_home(message: Message, state: FSMContext, users: LanguagePreferences) -> None:
    await state.clear()
    language = await _language(users, message.from_user.id)
    await message.answer(ADMIN_TEXT[language]["home"], reply_markup=admin_home_keyboard(language))


async def _has_draft(message: Message, state: FSMContext) -> bool:
    return isinstance(await state.get_value("admin_draft"), Draft)


async def _cancel(message: Message, state: FSMContext, users: LanguagePreferences) -> None:
    await state.clear()
    language = await _language(users, message.from_user.id)
    await message.answer(
        ADMIN_TEXT[language]["cancelled"], reply_markup=admin_home_keyboard(language)
    )


async def _show_categories(
    callback: CallbackQuery,
    catalog: CatalogRepository,
    language: str,
    page: int,
    *,
    cancelled: bool = False,
) -> None:
    labels = ADMIN_TEXT[language]
    categories = await catalog.list_admin_categories(offset=page * PAGE_SIZE, limit=PAGE_SIZE + 1)
    title = labels["category_list"]
    if not categories:
        title += f"\n\n{labels['empty']}"
    if cancelled:
        title = f"{labels['cancelled']}\n\n{title}"
    keyboard = admin_category_list_keyboard(
        language, list(categories[:PAGE_SIZE]), page, has_next=len(categories) > PAGE_SIZE
    )
    await edit_screen(callback, title, keyboard)


def _category_text(language: str, category: CatalogCategory) -> str:
    labels = ADMIN_TEXT[language]
    status = labels["visible"] if category.is_visible else labels["hidden"]
    return (
        f"{labels['name_vi']}: {category.name_vi}\n"
        f"{labels['name_en']}: {category.name_en}\n"
        f"{labels['sort_order']}: {category.sort_order}\n"
        f"{labels['status']}: {status}"
    )


async def _ask(
    message: Message, state: FSMContext, language: str, draft: Draft, *, error: str = ""
) -> None:
    labels = ADMIN_TEXT[language]
    prompt = f"{labels[draft.prompt]}\n\n{labels['prompt_help']}"
    if error:
        prompt = f"{labels[error]}\n\n{prompt}"
    sent = await message.answer(prompt, reply_markup=ForceReply(force_reply=True))
    await state.update_data(admin_draft=replace(draft, prompt_id=sent.message_id))


def _preview(language: str, draft: Draft) -> str:
    labels = ADMIN_TEXT[language]
    change = draft.change
    lines = [
        labels["preview"],
        "",
        f"{labels['name_vi']}: {change.name_vi}",
        f"{labels['name_en']}: {change.name_en}",
    ]
    if change.operation in {CategoryOperation.CREATE, CategoryOperation.REORDER}:
        lines.append(f"{labels['sort_order']}: {change.sort_order}")
    if change.operation in {
        CategoryOperation.CREATE,
        CategoryOperation.HIDE,
        CategoryOperation.PUBLISH,
    }:
        status = (
            labels["visible"] if change.operation == CategoryOperation.PUBLISH else labels["hidden"]
        )
        lines.append(f"{labels['status']}: {status}")
    if change.operation == CategoryOperation.HIDE:
        lines.extend(("", labels["hide_note"]))
    return "\n".join(lines)


async def _is_prompt_reply(message: Message, state: FSMContext) -> bool:
    if message.reply_to_message is None:
        return False
    if any(
        entity.type == MessageEntityType.BOT_COMMAND and entity.offset == 0
        for entity in message.entities or ()
    ):
        return False
    draft = await state.get_value("admin_draft")
    return isinstance(draft, Draft) and draft.prompt_id == message.reply_to_message.message_id


async def _collect(message: Message, state: FSMContext, users: LanguagePreferences) -> None:
    draft: Draft = await state.get_value("admin_draft")
    language = await _language(users, message.from_user.id)
    value = message.text or ""
    try:
        if draft.prompt == "prompt_order":
            change = replace(draft.change, sort_order=category_sort_order(value))
        elif draft.prompt == "prompt_vi":
            change = replace(draft.change, name_vi=category_name(value))
            await _ask(message, state, language, replace(draft, change=change, prompt="prompt_en"))
            return
        else:
            change = replace(draft.change, name_en=category_name(value))
    except ValueError:
        error = "invalid_order" if draft.prompt == "prompt_order" else "invalid_name"
        await _ask(message, state, language, draft, error=error)
        return
    preview = Draft(change, draft.page, token=token_hex(8))
    await state.update_data(admin_draft=preview)
    await message.answer(
        _preview(language, preview),
        reply_markup=admin_confirmation_keyboard(language, preview.token),
    )


async def _finish_draft(
    callback: CallbackQuery,
    state: FSMContext,
    catalog: CatalogRepository,
    language: str,
    button: AdminButton,
) -> None:
    labels = ADMIN_TEXT[language]
    draft = await state.get_value("admin_draft")
    if not isinstance(draft, Draft) or not draft.token or draft.token != button.token:
        await callback.answer(labels["expired"], show_alert=True)
        return
    if button.action == AdminAction.CANCEL:
        await state.clear()
        await callback.answer()
        await _show_categories(callback, catalog, language, draft.page, cancelled=True)
        return
    try:
        category_id = await catalog.save_category(
            draft.change, actor_telegram_id=callback.from_user.id
        )
    except SQLAlchemyError as error:
        logger.warning("Catalog admin write failed (%s)", type(error).__name__)
        await callback.answer(labels["save_failed"], show_alert=True)
        return
    await state.clear()
    if category_id is None:
        await callback.answer(labels["missing"], show_alert=True)
        return
    await callback.answer(labels["saved"])
    category = await catalog.get_admin_category(category_id)
    if category is not None:
        keyboard = admin_category_keyboard(language, category, draft.page)
        await edit_screen(
            callback, f"{labels['saved']}\n\n{_category_text(language, category)}", keyboard
        )


async def _select(
    callback: CallbackQuery,
    callback_data: AdminButton,
    state: FSMContext,
    users: LanguagePreferences,
    catalog: CatalogRepository,
) -> None:
    language = await _language(users, callback.from_user.id)
    labels = ADMIN_TEXT[language]
    button = callback_data
    action = button.action
    if not isinstance(callback.message, Message):
        await callback.answer(labels["expired"], show_alert=True)
        return
    if action in {AdminAction.CANCEL, AdminAction.CONFIRM}:
        await _finish_draft(callback, state, catalog, language, button)
        return
    await state.clear()
    if action == AdminAction.HOME:
        await callback.answer()
        await edit_screen(callback, labels["home"], admin_home_keyboard(language))
        return
    if action == AdminAction.LIST:
        await callback.answer()
        await _show_categories(callback, catalog, language, button.page)
        return
    if action == AdminAction.ADD:
        await callback.answer()
        draft = Draft(CategoryChange(CategoryOperation.CREATE), button.page, prompt="prompt_vi")
        await _ask(callback.message, state, language, draft)
        return
    category = await catalog.get_admin_category(button.category_id)
    if category is None:
        await callback.answer(labels["missing"], show_alert=True)
        return
    await callback.answer()
    if action == AdminAction.DETAIL:
        await edit_screen(
            callback,
            _category_text(language, category),
            admin_category_keyboard(language, category, button.page),
        )
        return
    change = CategoryChange(
        OPERATIONS[action], category.id, category.name_vi, category.name_en, category.sort_order
    )
    if action in {AdminAction.RENAME, AdminAction.REORDER}:
        prompt = "prompt_vi" if action == AdminAction.RENAME else "prompt_order"
        await _ask(callback.message, state, language, Draft(change, button.page, prompt=prompt))
        return
    draft = Draft(change, button.page, token=token_hex(8))
    await state.update_data(admin_draft=draft)
    await edit_screen(
        callback, _preview(language, draft), admin_confirmation_keyboard(language, draft.token)
    )


async def _invalid_button(callback: CallbackQuery, users: LanguagePreferences) -> None:
    language = await _language(users, callback.from_user.id)
    await callback.answer(ADMIN_TEXT[language]["expired"], show_alert=True)


async def _is_store_owner(
    event: Message | CallbackQuery, bot_context: BotContext | None = None
) -> bool:
    return (
        bot_context is not None
        and bot_context.owner_telegram_id is not None
        and event.from_user is not None
        and event.from_user.id == bot_context.owner_telegram_id
        and bot_context.has_module("store")
    )


def create_admin_router() -> Router:
    router = Router(name="admin")
    router.message.filter(F.chat.type == ChatType.PRIVATE, _is_store_owner)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE, _is_store_owner)
    router.message.register(_show_home, Command("admin"))
    router.message.register(_cancel, Command("cancel"), _has_draft)
    router.message.register(_collect, _is_prompt_reply)
    router.callback_query.register(_select, AdminButton.filter())
    router.callback_query.register(_invalid_button, F.data.startswith("admin:"))
    return router
