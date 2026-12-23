import html
import json
from datetime import UTC, datetime
from typing import Any

from aiogram import F, Router
from aiogram.enums import ChatType, MessageEntityType
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.keyboards import CatalogAction, CatalogButton
from resellerbot_studio.bot.localization import CHECKOUT_TEXT, catalog_price
from resellerbot_studio.bot.routers.catalog import handle_catalog_button
from resellerbot_studio.bot.routers.wallet import _is_topup_reply, send_topup_instructions_with_qr
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.checkout import (
    CheckoutDraft,
    CheckoutError,
    answer_requirement,
    cancel_checkout,
    confirm_wallet_purchase,
    prepare_pay_now_checkout,
    set_prompt_message_id,
    set_quantity,
)
from resellerbot_studio.db.inventory import available_count
from resellerbot_studio.db.models import CatalogProduct, CheckoutSession
from resellerbot_studio.db.wallets import get_balance
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.money import MAX_QUANTITY
from resellerbot_studio.store.notifications import support_contact_line
from resellerbot_studio.store.requirements import RequirementField, mask_requirement_answers
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


def _lang(value: str | None) -> str:
    return value if value in SUPPORTED_LANGUAGES else "vi"


async def _get_lang(users: LanguagePreferences, user_id: int) -> str:
    return _lang(await users.get_language(user_id))


def _checkout_error(lang: str, code: str) -> str:
    errors = CHECKOUT_TEXT[lang]["errors"]
    return errors.get(code, errors["default"])


def _draft_product_name(draft: CheckoutDraft, lang: str) -> str:
    return draft.product_name_vi if lang == "vi" else draft.product_name_en


def _next_unanswered_field(draft: CheckoutDraft) -> RequirementField | None:
    answered = set(draft.answered_fields)
    for field in draft.requirements.fields:
        if field.required and field.key not in answered:
            return field
    return None


async def _max_product_qty(
    session_factory: async_sessionmaker[AsyncSession],
    bot_id: int,
    product_id: int,
    quantity_fixed: int | None,
) -> int:
    if quantity_fixed is not None:
        return quantity_fixed
    async with session_factory() as session:
        prod = await session.scalar(
            select(CatalogProduct).where(
                CatalogProduct.bot_id == bot_id,
                CatalogProduct.id == product_id,
            )
        )
        if prod is None:
            return 1
        if prod.fulfillment_mode == "inventory":
            avail = await available_count(session, bot_id, product_id)
            return max(1, min(MAX_QUANTITY, avail))
        if prod.stock_quantity is not None:
            return max(1, min(MAX_QUANTITY, int(prod.stock_quantity)))
    return MAX_QUANTITY


def _render_confirm_screen(
    draft: CheckoutDraft,
    lang: str,
    *,
    current_balance_vnd: int | None = None,
) -> tuple[str, InlineKeyboardMarkup]:
    labels = CHECKOUT_TEXT[lang]
    total_text = catalog_price(
        lang, draft.total_vnd, base_currency=draft.base_currency, rate=draft.exchange_rate
    )
    lines = [
        labels["confirm_title"],
        f"{labels['product']}: {_draft_product_name(draft, lang)}",
        f"{labels['quantity']}: {draft.quantity}",
        f"{labels['subtotal']}: {total_text}",
        f"💵 {labels['total']}: {total_text}",
    ]
    if current_balance_vnd is not None:
        bal_text = catalog_price(
            lang,
            current_balance_vnd,
            base_currency=draft.base_currency,
            rate=draft.exchange_rate,
        )
        lines.append(f"💵 {labels['current_balance']}: {bal_text}")
    if draft.masked_answers:
        lines.append("")
        lines.append(f"{labels['inputs_label']}:")
        for key, value in draft.masked_answers.items():
            formatted = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
            lines.append(f"• {key}: {formatted}")
    if draft.total_vnd == 0:
        lines.extend(("", labels["confirm_free_order"]))
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=labels["confirm_free_btn"], callback_data=f"co:ok:{draft.id}"
                    )
                ]
            ]
        )
    else:
        lines.extend(("", labels["choose_payment"]))
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=labels["pay_wallet_btn"], callback_data=f"co:ok:{draft.id}"
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=labels["pay_now_btn"], callback_data=f"co:paynow:{draft.id}"
                    )
                ],
            ]
        )
    return "\n".join(lines), kb


async def _load_session_row(
    session_factory: async_sessionmaker[AsyncSession],
    bot_id: int,
    user_id: int,
    session_id: int,
) -> CheckoutSession | None:
    async with session_factory() as session:
        return await session.scalar(
            select(CheckoutSession).where(
                CheckoutSession.bot_id == bot_id,
                CheckoutSession.id == session_id,
                CheckoutSession.telegram_user_id == user_id,
            )
        )


def _draft_from_row_snapshot(row: CheckoutSession, cipher: SecretCipher) -> CheckoutDraft:
    from resellerbot_studio.db.checkout import _draft_from_row

    answers: dict[str, Any] = {}
    if row.answers_encrypted:
        try:
            loaded = json.loads(cipher.decrypt(row.answers_encrypted))
            if isinstance(loaded, dict):
                answers = loaded
        except ValueError:
            answers = {}
    variant = row.variant_json or {}
    mode = str(variant.get("fulfillment_mode") or "unconfigured")
    return _draft_from_row(row, fulfillment_mode=mode, answers=answers)


async def _prompt_next_field(
    message: Message,
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    draft: CheckoutDraft,
    lang: str,
    *,
    error_prefix: str = "",
) -> None:
    field = _next_unanswered_field(draft)
    if field is None:
        async with session_factory() as session:
            bal = await get_balance(session, scope, draft.telegram_user_id)
        text, kb = _render_confirm_screen(draft, lang, current_balance_vnd=bal)
        await message.answer(text, reply_markup=kb, parse_mode=None)
        return

    labels = CHECKOUT_TEXT[lang]
    if field.kind == "slot_months":
        prompt_text = labels["field_prompts"]["slot_months"]
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text=f"{m}m", callback_data=f"co:slot:{draft.id}:{m}")
                    for m in field.allowed_values
                ],
                [
                    InlineKeyboardButton(
                        text=labels["cancel_btn"], callback_data=f"co:cancel:{draft.id}"
                    )
                ],
            ]
        )
        await message.answer(prompt_text, reply_markup=kb, parse_mode=None)
        return

    prompt_body = labels["field_prompts"][field.kind].format(qty=draft.quantity)
    parts = [p for p in (error_prefix, prompt_body, labels["prompt_help"]) if p]
    sent = await message.answer("\n\n".join(parts), reply_markup=None, parse_mode=None)
    await set_prompt_message_id(
        session_factory, scope, draft.telegram_user_id, draft.confirmation_id, sent.message_id
    )


async def handle_checkout_callback(
    callback: CallbackQuery,
    catalog: CatalogRepository,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    lang = await _get_lang(users, callback.from_user.id)
    if session_factory is None or cipher is None or store_scope is None:
        await callback.answer(_checkout_error(lang, "default"), show_alert=True)
        return
    data = callback.data or ""
    parts = data.split(":")
    if len(parts) < 3 or parts[0] != "co":
        await callback.answer(_checkout_error(lang, "session_not_found"), show_alert=True)
        return
    action = parts[1]
    raw_id = parts[2]
    if not raw_id.isascii() or not raw_id.isdecimal():
        await callback.answer(_checkout_error(lang, "session_not_found"), show_alert=True)
        return
    target_id = int(raw_id)
    user_id = callback.from_user.id

    if action == "start":
        # Restock cards sent before the catalog switch still carry co:start:<product_id>.
        if len(parts) != 3 or not 0 < target_id <= 2**63 - 1:
            await callback.answer(_checkout_error(lang, "product_not_found"), show_alert=True)
            return
        await handle_catalog_button(
            callback,
            users,
            catalog,
            CatalogButton(action=CatalogAction.PRODUCT, item_id=target_id),
            bot_context,
            session_factory=session_factory,
            cipher=cipher,
        )
        return

    if action in {"q", "next"}:
        await callback.answer(CHECKOUT_TEXT[lang]["retired_quantity_buttons"], show_alert=True)
        return

    row = await _load_session_row(session_factory, bot_context.bot_id, user_id, target_id)
    if row is None:
        await callback.answer(_checkout_error(lang, "session_not_found"), show_alert=True)
        return

    if action == "cancel":
        await cancel_checkout(session_factory, store_scope, user_id, row.confirmation_id)
        await callback.answer()
        if isinstance(callback.message, Message):
            await callback.message.edit_text(
                CHECKOUT_TEXT[lang]["cancelled"], reply_markup=None, parse_mode=None
            )
        return

    if action == "paynow":
        try:
            instr = await prepare_pay_now_checkout(
                session_factory,
                cipher,
                store_scope,
                user_id,
                confirmation_id=row.confirmation_id,
                usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
            )
        except CheckoutError as exc:
            await callback.answer(_checkout_error(lang, exc.code), show_alert=True)
            return
        await callback.answer()
        if isinstance(callback.message, Message):
            await send_topup_instructions_with_qr(
                callback.message,
                instr,
                lang,
                bot_context,
                note_text=CHECKOUT_TEXT[lang]["pay_now_note"],
                show_new_topup_btn=False,
            )
        return

    if action == "slot" and len(parts) == 4 and parts[3].isascii() and parts[3].isdecimal():
        months = int(parts[3])
        try:
            draft = await answer_requirement(
                session_factory,
                cipher,
                store_scope,
                user_id,
                confirmation_id=row.confirmation_id,
                field_key="slot_months",
                value=months,
                quote_version=row.quote_version,
            )
        except CheckoutError as exc:
            await callback.answer(_checkout_error(lang, exc.code), show_alert=True)
            return
        await callback.answer()
        if isinstance(callback.message, Message):
            await _prompt_next_field(callback.message, session_factory, store_scope, draft, lang)
        return

    if action == "ok":
        try:
            receipt = await confirm_wallet_purchase(
                session_factory,
                cipher,
                store_scope,
                user_id,
                confirmation_id=row.confirmation_id,
                usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
            )
        except CheckoutError as exc:
            await callback.answer(_checkout_error(lang, exc.code), show_alert=True)
            return
        await callback.answer()
        labels = CHECKOUT_TEXT[lang]
        total_text = catalog_price(
            lang,
            receipt.total_vnd,
            base_currency=receipt.base_currency,
            rate=receipt.exchange_rate,
        )
        balance_vnd = receipt.balance_after_vnd
        if balance_vnd is None:
            async with session_factory() as session:
                balance_vnd = await get_balance(session, store_scope, user_id)
        bal_text = catalog_price(
            lang, balance_vnd, base_currency=receipt.base_currency, rate=receipt.exchange_rate
        )
        note_key = (
            "delivery_completed"
            if receipt.status == "completed"
            else "delivery_manual"
            if receipt.fulfillment_mode == "manual"
            else "delivery_auto"
        )
        product_name = receipt.product_name_vi if lang == "vi" else receipt.product_name_en
        support_line = support_contact_line(lang, bot_context.telegram_support_handles)
        lines = [
            f"<b>{html.escape(labels['order_created'], quote=False)}</b>",
            "",
            f"🆔 {html.escape(labels['order_code'], quote=False)}: "
            f"<code>{html.escape(receipt.order_code, quote=False)}</code>",
            f"🛍 {html.escape(labels['product'], quote=False)}: "
            f"{html.escape(product_name, quote=False)} × {receipt.quantity}",
            f"💰 {html.escape(labels['total'], quote=False)}: "
            f"{html.escape(total_text, quote=False)}",
            f"💳 {html.escape(labels['balance_after'], quote=False)}: "
            f"{html.escape(bal_text, quote=False)}",
            "",
            html.escape(labels[note_key], quote=False),
            html.escape(support_line, quote=False),
        ]
        if receipt.replayed:
            lines.append(f"ℹ️ {html.escape(labels['replayed_note'], quote=False)}")
        if isinstance(callback.message, Message):
            await callback.message.edit_text("\n".join(lines), reply_markup=None, parse_mode="HTML")
        return

    await callback.answer(_checkout_error(lang, "default"), show_alert=True)


def _is_quick_menu_label(text: str | None, bot_context: BotContext) -> bool:
    if not text:
        return False
    for row in bot_context.menu_rows(inline=False):
        for button in row:
            if text in (button.label.en, button.label.vi):
                return True
    return False


def _parse_positive_int(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned.isascii() or not cleaned.isdecimal():
        return None
    value = int(cleaned)
    return value if value > 0 else None


async def _find_active_input_session(
    message: Message,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> CheckoutSession | None:
    if message.from_user is None or session_factory is None or not message.text:
        return None
    if message.text.startswith("/"):
        return None
    if any(
        entity.type == MessageEntityType.BOT_COMMAND and entity.offset == 0
        for entity in message.entities or ()
    ):
        return None
    if _is_quick_menu_label(message.text, bot_context):
        return None
    if _is_topup_reply(message):
        return None
    now = datetime.now(UTC)
    async with session_factory() as session:
        if message.reply_to_message is not None:
            by_reply = await session.scalar(
                select(CheckoutSession).where(
                    CheckoutSession.bot_id == bot_context.bot_id,
                    CheckoutSession.telegram_user_id == message.from_user.id,
                    CheckoutSession.status == "draft",
                    CheckoutSession.step.in_(("quantity", "requirements")),
                    CheckoutSession.prompt_message_id == message.reply_to_message.message_id,
                )
            )
            if by_reply is not None:
                exp = by_reply.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=UTC)
                return by_reply if exp >= now else None
        latest = await session.scalar(
            select(CheckoutSession)
            .where(
                CheckoutSession.bot_id == bot_context.bot_id,
                CheckoutSession.telegram_user_id == message.from_user.id,
                CheckoutSession.status == "draft",
                CheckoutSession.step.in_(("quantity", "requirements")),
            )
            .order_by(desc(CheckoutSession.id))
            .limit(1)
        )
        if latest is None:
            return None
        exp = latest.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        return latest if exp >= now else None


async def _has_active_checkout_input(
    message: Message,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    return (await _find_active_input_session(message, bot_context, session_factory)) is not None


async def _has_active_checkout_draft(
    message: Message,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    if message.from_user is None or session_factory is None:
        return False
    async with session_factory() as session:
        row_id = await session.scalar(
            select(CheckoutSession.id).where(
                CheckoutSession.bot_id == bot_context.bot_id,
                CheckoutSession.telegram_user_id == message.from_user.id,
                CheckoutSession.status == "draft",
            )
        )
    return row_id is not None


async def handle_checkout_cancel(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    if message.from_user is None or session_factory is None or store_scope is None:
        return
    lang = await _get_lang(users, message.from_user.id)
    async with session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(CheckoutSession.confirmation_id).where(
                        CheckoutSession.bot_id == bot_context.bot_id,
                        CheckoutSession.telegram_user_id == message.from_user.id,
                        CheckoutSession.status == "draft",
                    )
                )
            ).all()
        )
    for conf_id in rows:
        await cancel_checkout(session_factory, store_scope, message.from_user.id, conf_id)
    await message.answer(CHECKOUT_TEXT[lang]["cancelled"], parse_mode=None)


async def handle_checkout_input(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    if (
        message.from_user is None
        or session_factory is None
        or cipher is None
        or store_scope is None
    ):
        return
    row = await _find_active_input_session(message, bot_context, session_factory)
    if row is None:
        return
    lang = await _get_lang(users, message.from_user.id)
    draft = _draft_from_row_snapshot(row, cipher)

    if row.step == "quantity":
        max_qty = await _max_product_qty(
            session_factory, bot_context.bot_id, draft.product_id, draft.quantity_fixed
        )
        min_qty = draft.quantity_fixed if draft.quantity_fixed is not None else 1
        qty = _parse_positive_int(message.text)
        if qty is None or not (min_qty <= qty <= max_qty):
            await message.answer(
                CHECKOUT_TEXT[lang]["invalid_quantity_range"].format(
                    min_qty=min_qty, max_qty=max_qty
                ),
                parse_mode=None,
            )
            return
        try:
            updated = await set_quantity(
                session_factory,
                store_scope,
                message.from_user.id,
                confirmation_id=row.confirmation_id,
                quantity=qty,
                quote_version=row.quote_version,
                usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
            )
        except CheckoutError as exc:
            await message.answer(_checkout_error(lang, exc.code), parse_mode=None)
            return
        await _prompt_next_field(message, session_factory, store_scope, updated, lang)
        return

    field = _next_unanswered_field(draft)
    if field is None:
        async with session_factory() as session:
            bal = await get_balance(session, store_scope, message.from_user.id)
        text, kb = _render_confirm_screen(draft, lang, current_balance_vnd=bal)
        await message.answer(text, reply_markup=kb, parse_mode=None)
        return

    raw_text = message.text or ""
    use_auto_qty = field.kind == "account_list" and draft.quantity_fixed is None
    if field.kind == "account_list":
        value: Any = [line.strip() for line in raw_text.splitlines() if line.strip()]
    else:
        value = raw_text.strip()

    try:
        updated = await answer_requirement(
            session_factory,
            cipher,
            store_scope,
            message.from_user.id,
            confirmation_id=row.confirmation_id,
            field_key=field.key,
            value=value,
            quote_version=row.quote_version,
            auto_quantity=use_auto_qty,
            usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
        )
    except CheckoutError as exc:
        err = _checkout_error(lang, exc.code)
        if exc.code in {
            "invalid_requirement_answer",
            "invalid_quantity",
            "out_of_stock",
            "insufficient_inventory",
        }:
            await _prompt_next_field(
                message, session_factory, store_scope, draft, lang, error_prefix=err
            )
            return
        await message.answer(err, parse_mode=None)
        return

    await _prompt_next_field(message, session_factory, store_scope, updated, lang)


def create_checkout_router() -> Router:
    router = Router(name="checkout")
    private_cb = F.message.chat.type == ChatType.PRIVATE
    private_msg = F.chat.type == ChatType.PRIVATE
    router.callback_query.register(handle_checkout_callback, F.data.startswith("co:"), private_cb)
    router.message.register(
        handle_checkout_cancel,
        Command("cancel"),
        private_msg,
        _has_active_checkout_draft,
    )
    router.message.register(
        handle_checkout_input,
        private_msg,
        F.text,
        _has_active_checkout_input,
    )
    return router


__all__ = ["create_checkout_router", "mask_requirement_answers"]
