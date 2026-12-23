import json
import logging
import re
from dataclasses import dataclass, replace
from secrets import token_hex

from aiogram import F, Router
from aiogram.enums import ChatType, MessageEntityType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ForceReply, Message
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.keyboards import (
    AdminAction,
    AdminButton,
    admin_category_keyboard,
    admin_category_list_keyboard,
    admin_confirmation_keyboard,
    admin_home_keyboard,
    admin_manual_confirm_keyboard,
    admin_manual_detail_keyboard,
    admin_manual_queue_keyboard,
)
from resellerbot_studio.bot.localization import ADMIN_TEXT, catalog_price
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    category_name,
    category_sort_order,
)
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.models import CatalogCategory, Order
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.fulfillment import (
    FulfillmentConflictError,
    FulfillmentNotFoundError,
    FulfillmentValidationError,
    deliver_manual,
)
from resellerbot_studio.store.requirements import mask_requirement_answers
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

logger = logging.getLogger(__name__)
PAGE_SIZE = 8
_MANUAL_TAG_RE = re.compile(r"\[MD:(\d+):v(\d+)\]")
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


@dataclass(frozen=True)
class ManualDeliveryDraft:
    order_id: int
    order_code: str
    expected_version: int
    content_encrypted: str
    idem_key: str
    page: int
    token: str


async def _language(users: LanguagePreferences, user_id: int) -> str:
    language = await users.get_language(user_id)
    return language if language in SUPPORTED_LANGUAGES else "en"


def _home_kb(
    language: str,
    session_factory: async_sessionmaker[AsyncSession] | None,
    cipher: SecretCipher | None,
):
    return admin_home_keyboard(
        language, show_manual_delivery=session_factory is not None and cipher is not None
    )


async def _show_home(
    message: Message,
    state: FSMContext,
    users: LanguagePreferences,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
) -> None:
    await state.clear()
    language = await _language(users, message.from_user.id)
    await message.answer(
        ADMIN_TEXT[language]["home"], reply_markup=_home_kb(language, session_factory, cipher)
    )


async def _has_draft(message: Message, state: FSMContext) -> bool:
    return isinstance(await state.get_value("admin_draft"), Draft) or isinstance(
        await state.get_value("manual_draft"), ManualDeliveryDraft
    )


async def _cancel(
    message: Message,
    state: FSMContext,
    users: LanguagePreferences,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
) -> None:
    await state.clear()
    language = await _language(users, message.from_user.id)
    await message.answer(
        ADMIN_TEXT[language]["cancelled"],
        reply_markup=_home_kb(language, session_factory, cipher),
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


def _is_manual_prompt_reply(message: Message) -> bool:
    reply = message.reply_to_message
    if reply is None or not reply.text:
        return False
    if any(
        entity.type == MessageEntityType.BOT_COMMAND and entity.offset == 0
        for entity in message.entities or ()
    ):
        return False
    if reply.from_user is not None and not reply.from_user.is_bot:
        return False
    return _MANUAL_TAG_RE.search(reply.text) is not None


async def _show_manual_queue(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
    bot_context: BotContext,
    language: str,
    page: int,
) -> None:
    labels = ADMIN_TEXT[language]
    safe_page = max(0, page)
    async with session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(Order)
                    .where(
                        Order.bot_id == bot_context.bot_id,
                        Order.fulfillment_mode == "manual",
                        Order.status.in_(("pending", "processing")),
                    )
                    .order_by(Order.created_at.asc(), Order.id.asc())
                    .offset(safe_page * PAGE_SIZE)
                    .limit(PAGE_SIZE + 1)
                )
            ).all()
        )
    has_next = len(rows) > PAGE_SIZE
    items = [
        (
            int(order.id),
            order.order_code,
            order.product_name_vi if language == "vi" else order.product_name_en,
            int(order.quantity),
        )
        for order in rows[:PAGE_SIZE]
    ]
    text = labels["manual_queue_title"]
    if not items:
        text = f"{text}\n\n{labels['manual_empty']}"
    kb = admin_manual_queue_keyboard(language, items, safe_page, has_next)
    await edit_screen(callback, text, kb)


def _masked_order_targets(cipher: SecretCipher, encrypted: str | None) -> str:
    if not encrypted:
        return ""
    try:
        parsed = json.loads(cipher.decrypt(encrypted))
    except ValueError:
        return ""
    if not isinstance(parsed, dict):
        return ""
    masked = mask_requirement_answers(parsed)
    parts = []
    for k, v in masked.items():
        val = ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)
        parts.append(f"{k}: {val}")
    return "; ".join(parts)


async def _collect_manual_delivery(
    message: Message,
    state: FSMContext,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
) -> None:
    if session_factory is None or cipher is None or message.reply_to_message is None:
        return
    language = await _language(users, message.from_user.id)
    labels = ADMIN_TEXT[language]
    match = _MANUAL_TAG_RE.search(message.reply_to_message.text or "")
    if match is None:
        return
    order_id, expected_version = int(match.group(1)), int(match.group(2))
    content = (message.text or "").strip()
    if not content:
        await message.answer(labels["manual_invalid"], parse_mode=None)
        return
    async with session_factory() as session:
        order = await session.scalar(
            select(Order).where(
                Order.bot_id == bot_context.bot_id,
                Order.id == order_id,
                Order.fulfillment_mode == "manual",
            )
        )
    if order is None or order.status not in {"pending", "processing"}:
        await message.answer(labels["manual_missing"], parse_mode=None)
        return
    if order.version != expected_version:
        await message.answer(labels["manual_conflict"], parse_mode=None)
        return

    token = token_hex(8)
    idem_key = f"tg:{bot_context.bot_id}:{order.id}:{message.message_id}"
    draft = ManualDeliveryDraft(
        order_id=int(order.id),
        order_code=order.order_code,
        expected_version=int(order.version),
        content_encrypted=cipher.encrypt(content),
        idem_key=idem_key,
        page=0,
        token=token,
    )
    await state.update_data(manual_draft=draft)
    preview = labels["manual_preview"].format(
        code=order.order_code,
        length=len(content),
        lines=len(content.splitlines()),
    )
    await message.answer(
        preview,
        reply_markup=admin_manual_confirm_keyboard(language, token),
        parse_mode=None,
    )


async def _finish_manual_draft(
    callback: CallbackQuery,
    state: FSMContext,
    language: str,
    button: AdminButton,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None,
    cipher: SecretCipher | None,
    store_scope: StoreScope | None,
) -> None:
    labels = ADMIN_TEXT[language]
    draft = await state.get_value("manual_draft")
    if (
        not isinstance(draft, ManualDeliveryDraft)
        or not draft.token
        or draft.token != button.token
        or session_factory is None
        or cipher is None
        or store_scope is None
    ):
        await callback.answer(labels["expired"], show_alert=True)
        return
    if button.action == AdminAction.MANUAL_CANCEL:
        await state.clear()
        await callback.answer()
        await _show_manual_queue(callback, session_factory, bot_context, language, draft.page)
        return

    content = cipher.decrypt(draft.content_encrypted)
    try:
        receipt = await deliver_manual(
            session_factory,
            cipher,
            store_scope,
            order_id=draft.order_id,
            actor_kind="telegram_owner",
            actor_id=str(callback.from_user.id),
            content=content,
            idempotency_key=draft.idem_key,
            expected_version=draft.expected_version,
        )
    except FulfillmentValidationError:
        await callback.answer(labels["manual_invalid"], show_alert=True)
        return
    except FulfillmentConflictError:
        await state.clear()
        await callback.answer(labels["manual_conflict"], show_alert=True)
        return
    except FulfillmentNotFoundError:
        await state.clear()
        await callback.answer(labels["manual_missing"], show_alert=True)
        return

    await state.clear()
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            labels["manual_done"].format(code=receipt.order_code),
            reply_markup=_home_kb(language, session_factory, cipher),
            parse_mode=None,
        )


async def _select(
    callback: CallbackQuery,
    callback_data: AdminButton,
    state: FSMContext,
    users: LanguagePreferences,
    catalog: CatalogRepository,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
    store_scope: StoreScope | None = None,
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
    if action in {AdminAction.MANUAL_CONFIRM, AdminAction.MANUAL_CANCEL}:
        await _finish_manual_draft(
            callback, state, language, button, bot_context, session_factory, cipher, store_scope
        )
        return
    await state.clear()
    if action == AdminAction.HOME:
        await callback.answer()
        await edit_screen(callback, labels["home"], _home_kb(language, session_factory, cipher))
        return
    if action == AdminAction.MANUAL_LIST:
        if session_factory is None or cipher is None:
            await callback.answer(labels["expired"], show_alert=True)
            return
        await callback.answer()
        await _show_manual_queue(callback, session_factory, bot_context, language, button.page)
        return
    if action in {AdminAction.MANUAL_DETAIL, AdminAction.MANUAL_DELIVER}:
        if session_factory is None or cipher is None:
            await callback.answer(labels["expired"], show_alert=True)
            return
        async with session_factory() as session:
            order = await session.scalar(
                select(Order).where(
                    Order.bot_id == bot_context.bot_id,
                    Order.id == button.category_id,
                    Order.fulfillment_mode == "manual",
                )
            )
        if order is None or order.status not in {"pending", "processing"}:
            await callback.answer(labels["manual_missing"], show_alert=True)
            return
        await callback.answer()
        if action == AdminAction.MANUAL_DETAIL:
            name = order.product_name_vi if language == "vi" else order.product_name_en
            total_text = catalog_price(
                language,
                int(order.total_vnd),
                base_currency=order.base_currency,
                rate=order.exchange_rate,
            )
            lines = [
                f"{order.order_code}",
                f"{name} x{order.quantity}",
                f"{total_text}",
                f"Status: {order.status}",
            ]
            target = _masked_order_targets(cipher, order.answers_encrypted)
            if target:
                lines.append(f"{labels['manual_target']}: {target}")
            kb = admin_manual_detail_keyboard(language, int(order.id), button.page)
            if isinstance(callback.message, Message):
                await callback.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode=None)
            return
        tag = f"[MD:{order.id}:v{order.version}]"
        prompt = f"{tag}\n\n{labels['manual_prompt'].format(code=order.order_code)}"
        await callback.message.answer(
            prompt, reply_markup=ForceReply(force_reply=True), parse_mode=None
        )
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
    router.message.register(_collect_manual_delivery, F.text, _is_manual_prompt_reply)
    router.message.register(_collect, _is_prompt_reply)
    router.callback_query.register(_select, AdminButton.filter())
    router.callback_query.register(_invalid_button, F.data.startswith("admin:"))
    return router
