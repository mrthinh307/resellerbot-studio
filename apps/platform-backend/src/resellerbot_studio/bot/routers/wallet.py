import html
import math
from datetime import UTC, datetime

from aiogram import Bot, F, Router
from aiogram.enums import ChatType, MessageEntityType
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import (
    CallbackQuery,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.keyboards import back_button
from resellerbot_studio.bot.localization import STORE_DISABLED_TEXT, WALLET_TEXT, catalog_price
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.db.banking import TopupError
from resellerbot_studio.db.models import CheckoutSession, WalletTopup
from resellerbot_studio.db.store_jobs import enqueue
from resellerbot_studio.store.scope import INT64_MAX, StoreScope
from resellerbot_studio.store.topups import TopupInstructions, build_sepay_qr_url, create_topup
from resellerbot_studio.store.wallet import WalletService
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

HISTORY_PAGE_SIZE = 8
_TOPUP_STATUS_ICONS = {
    "pending": "⏳",
    "paid": "✅",
    "expired": "⌛",
    "cancelled": "❌",
}


def _format_status(status: str) -> str:
    raw = (status or "").strip()
    label = raw.replace("_", " ").title() or "Unknown"
    icon = _TOPUP_STATUS_ICONS.get(raw.lower(), "ℹ️")
    return f"{label} {icon}"


def _format_expiry(expires_at: datetime | None, lang: str, *, now: datetime | None = None) -> str:
    labels = WALLET_TEXT[_lang(lang)]
    if expires_at is None:
        return ""
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    current = now if now is not None else datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    remaining_seconds = (expires_at - current).total_seconds()
    if remaining_seconds <= 0:
        return labels["expired"]
    minutes = max(1, math.ceil(remaining_seconds / 60))
    return labels["expires_in"].format(minutes=minutes)


def _lang(value: str | None) -> str:
    return value if value in SUPPORTED_LANGUAGES else "vi"


async def _get_lang(users: LanguagePreferences, user_id: int) -> str:
    return _lang(await users.get_language(user_id))


def _parse_vnd_amount(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = raw.strip().replace(".", "").replace(",", "").replace(" ", "")
    if not cleaned.isascii() or not cleaned.isdecimal():
        return None
    amount = int(cleaned)
    if amount <= 0 or amount > INT64_MAX:
        return None
    return amount


def _format_ts(dt) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _wallet_home_keyboard(language: str, *, store_enabled: bool) -> InlineKeyboardMarkup:
    labels = WALLET_TEXT[language]
    rows: list[list[InlineKeyboardButton]] = []
    if store_enabled:
        rows.append([InlineKeyboardButton(text=labels["topup_btn"], callback_data="wl:topup")])
    rows.append([InlineKeyboardButton(text=labels["history_btn"], callback_data="wl:hist:0")])
    rows.append([back_button(language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def wallet_home_screen(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    language: str,
    ctx: BotContext,
) -> tuple[str, InlineKeyboardMarkup]:
    lang = _lang(language)
    labels = WALLET_TEXT[lang]
    svc = WalletService(session_factory)
    wallet = await svc.get_wallet(scope, user_id)
    balance_vnd = wallet.balance_vnd if wallet is not None else 0
    balance_text = catalog_price(
        lang, balance_vnd, base_currency=ctx.base_currency, rate=ctx.usd_to_vnd_rate
    )
    lines = [
        labels["title"],
        "",
        f"{labels['balance']}: {balance_text}",
    ]
    if wallet is not None and wallet.deposit_code:
        lines.append(f"{labels['deposit_code']}: {wallet.deposit_code}")
    return "\n".join(lines), _wallet_home_keyboard(lang, store_enabled=ctx.has_module("store"))


async def _wallet_history_screen(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    language: str,
    ctx: BotContext,
    page: int,
) -> tuple[str, InlineKeyboardMarkup]:
    lang = _lang(language)
    labels = WALLET_TEXT[lang]
    safe_page = max(0, page)
    svc = WalletService(session_factory)
    entries, total = await svc.list_entries(
        scope, user_id, limit=HISTORY_PAGE_SIZE, offset=safe_page * HISTORY_PAGE_SIZE
    )
    if not entries and safe_page > 0:
        return await _wallet_history_screen(session_factory, scope, user_id, lang, ctx, page=0)

    lines = [labels["history_title"], ""]
    if not entries:
        lines.append(labels["history_empty"])
    else:
        for entry in entries:
            kind_label = labels.get(f"kind_{entry.kind}", entry.kind)
            sign = "+" if entry.delta_vnd > 0 else "-"
            delta_text = catalog_price(
                lang,
                abs(int(entry.delta_vnd)),
                base_currency=ctx.base_currency,
                rate=ctx.usd_to_vnd_rate,
            )
            after_text = catalog_price(
                lang,
                int(entry.balance_after_vnd),
                base_currency=ctx.base_currency,
                rate=ctx.usd_to_vnd_rate,
            )
            ts = _format_ts(entry.created_at)
            reason = f" · {entry.reason}" if entry.reason else ""
            lines.append(f"• {kind_label} {sign}{delta_text} ({after_text}) [{ts}]{reason}")

    rows: list[list[InlineKeyboardButton]] = []
    nav: list[InlineKeyboardButton] = []
    if safe_page > 0:
        nav.append(InlineKeyboardButton(text="◀", callback_data=f"wl:hist:{safe_page - 1}"))
    if (safe_page + 1) * HISTORY_PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="▶", callback_data=f"wl:hist:{safe_page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text=labels["back_wallet"], callback_data="wl:home")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def _is_topup_reply(message: Message, bot: Bot | None = None) -> bool:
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
    vi_tag = WALLET_TEXT["vi"]["topup_prompt_tag"]
    en_tag = WALLET_TEXT["en"]["topup_prompt_tag"]
    return reply.text.startswith(vi_tag) or reply.text.startswith(en_tag)


async def handle_wallet_callback(
    callback: CallbackQuery,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    if session_factory is None or store_scope is None:
        await callback.answer(
            WALLET_TEXT[await _get_lang(users, callback.from_user.id)]["errors"]["default"],
            show_alert=True,
        )
        return
    lang = await _get_lang(users, callback.from_user.id)
    labels = WALLET_TEXT[lang]
    data = callback.data or ""

    if data == "wl:home":
        await callback.answer()
        text, kb = await wallet_home_screen(
            session_factory, store_scope, callback.from_user.id, lang, bot_context
        )
        await edit_screen(callback, text, kb)
        return

    if data.startswith("wl:hist:"):
        raw_page = data.removeprefix("wl:hist:")
        page = int(raw_page) if raw_page.isascii() and raw_page.isdecimal() else 0
        await callback.answer()
        text, kb = await _wallet_history_screen(
            session_factory, store_scope, callback.from_user.id, lang, bot_context, page
        )
        if not isinstance(callback.message, Message):
            return
        await callback.message.edit_text(text, reply_markup=kb, parse_mode=None)
        return

    if data == "wl:topup":
        if not bot_context.has_module("store"):
            await callback.answer(STORE_DISABLED_TEXT[lang], show_alert=True)
            return
        await callback.answer()
        if isinstance(callback.message, Message):
            prompt = f"{labels['topup_prompt_tag']}\n\n{labels['topup_prompt_body']}"
            await callback.message.answer(
                prompt, reply_markup=ForceReply(force_reply=True), parse_mode=None
            )
        return

    if data.startswith("wl:chk:"):
        raw_id = data.removeprefix("wl:chk:")
        if not raw_id.isascii() or not raw_id.isdecimal():
            await callback.answer(labels["topup_not_found"], show_alert=True)
            return
        topup_id = int(raw_id)
        product_line = ""
        async with session_factory() as session:
            row = await session.scalar(
                select(WalletTopup).where(
                    WalletTopup.bot_id == store_scope.bot_id,
                    WalletTopup.id == topup_id,
                    WalletTopup.telegram_user_id == callback.from_user.id,
                )
            )
            if row is not None and row.request_key.startswith("paynow:"):
                confirmation_id = row.request_key.removeprefix("paynow:")
                cs = await session.scalar(
                    select(CheckoutSession).where(
                        CheckoutSession.bot_id == store_scope.bot_id,
                        CheckoutSession.confirmation_id == confirmation_id,
                        CheckoutSession.telegram_user_id == callback.from_user.id,
                    )
                )
                if cs is not None:
                    product_name = cs.product_name_en if lang == "en" else cs.product_name_vi
                    product_label = "Product" if lang == "en" else "Sản phẩm"
                    product_line = f"🛍 {product_label}: {product_name} × {cs.quantity}"
        if row is None:
            await callback.answer(labels["topup_not_found"], show_alert=True)
            return
        amount_text = catalog_price(
            lang,
            int(row.expected_vnd),
            base_currency=bot_context.base_currency,
            rate=bot_context.usd_to_vnd_rate,
        )
        status_text = _format_status(row.status)
        if product_line:
            base_msg = labels["topup_status_msg"].format(
                code=row.full_code, status=status_text, amount=amount_text
            )
            first_line, _, rest = base_msg.partition("\n")
            msg = f"{first_line}\n{product_line}\n{rest}"
            if len(msg) > 200:
                budget = 200 - len(first_line) - len(rest) - 6
                suffix = f" × {cs.quantity}" if cs is not None else ""
                product_label = "Product" if lang == "en" else "Sản phẩm"
                name_budget = max(8, budget - len(f"🛍 {product_label}: ") - len(suffix))
                short_name = (
                    (cs.product_name_en if lang == "en" else cs.product_name_vi)[:name_budget]
                    if cs is not None
                    else ""
                )
                msg = (f"{first_line}\n🛍 {product_label}: {short_name}…{suffix}\n{rest}")[:200]
        else:
            msg = labels["topup_status_msg"].format(
                code=row.full_code, status=status_text, amount=amount_text
            )
        await callback.answer(msg, show_alert=True)
        return

    await callback.answer(labels["topup_not_found"], show_alert=True)


async def send_topup_instructions_with_qr(
    message: Message,
    instr: TopupInstructions,
    lang: str,
    bot_context: BotContext,
    *,
    note_text: str | None = None,
    show_new_topup_btn: bool = True,
) -> None:
    """Send SePay VietQR photo + HTML transfer details, falling back to text if photo fails."""
    labels = WALLET_TEXT[_lang(lang)]
    amount_text = catalog_price(
        _lang(lang),
        instr.expected_vnd,
        base_currency=bot_context.base_currency,
        rate=bot_context.usd_to_vnd_rate,
    )
    expires_text = _format_expiry(instr.expires_at, lang)
    lines = [
        f"<b>{html.escape(labels['topup_header'])}</b>",
        "",
        f"🏛 {html.escape(labels['bank_code'])}: {html.escape(instr.bank_code)}",
        f"💳 {html.escape(labels['account_number'])}: <code>{html.escape(instr.account_number)}</code>",
        f"💰 {html.escape(labels['amount'])}: <b>{html.escape(amount_text)}</b>",
        f"📌 {html.escape(labels['transfer_code'])}: <code>{html.escape(instr.full_code)}</code>",
        f"📊 {html.escape(labels['status_label'])}: {html.escape(_format_status(instr.status))}",
        f"⏱ {html.escape(expires_text)}",
        "",
        html.escape(note_text or labels["topup_note"]),
    ]
    caption = "\n".join(lines)[:1024]
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=labels["check_status_btn"], callback_data=f"wl:chk:{instr.topup_id}"
            )
        ]
    ]
    if show_new_topup_btn:
        rows.append([InlineKeyboardButton(text=labels["new_topup_btn"], callback_data="wl:topup")])
    rows.append([InlineKeyboardButton(text=labels["back_wallet"], callback_data="wl:home")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)

    qr_url = build_sepay_qr_url(
        instr.bank_code, instr.account_number, instr.expected_vnd, instr.full_code
    )
    try:
        await message.answer_photo(
            photo=qr_url, caption=caption, reply_markup=kb, parse_mode="HTML"
        )
    except (TelegramBadRequest, TelegramNetworkError):
        await message.answer(caption, reply_markup=kb, parse_mode="HTML")


async def handle_topup_amount_reply(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    if message.from_user is None or session_factory is None or store_scope is None:
        return
    lang = await _get_lang(users, message.from_user.id)
    labels = WALLET_TEXT[lang]
    if not bot_context.has_module("store"):
        await message.answer(STORE_DISABLED_TEXT[lang], parse_mode=None)
        return

    amount = _parse_vnd_amount(message.text)
    if amount is None:
        prompt = f"{labels['topup_prompt_tag']}\n\n{labels['invalid_amount']}"
        await message.answer(prompt, reply_markup=ForceReply(force_reply=True), parse_mode=None)
        return

    request_key = (
        f"tg:{bot_context.bot_id}:{message.from_user.id}:{message.chat.id}:{message.message_id}"
    )
    try:
        instr = await create_topup(
            session_factory,
            store_scope,
            message.from_user.id,
            expected_vnd=amount,
            request_key=request_key,
        )
    except TopupError as exc:
        err_text = labels["errors"].get(exc.code, labels["errors"]["default"])
        await message.answer(err_text, parse_mode=None)
        return

    if instr.status == "pending":
        async with session_factory.begin() as session:
            await enqueue(
                session,
                store_scope,
                kind="topup_expire",
                ref_id=str(instr.topup_id),
                dedup_key=f"topup_expire:{instr.topup_id}",
                available_at=instr.expires_at,
            )

    await send_topup_instructions_with_qr(message, instr, lang, bot_context)


def create_wallet_router() -> Router:
    router = Router(name="wallet")
    private_cb = F.message.chat.type == ChatType.PRIVATE
    private_msg = F.chat.type == ChatType.PRIVATE
    router.callback_query.register(handle_wallet_callback, F.data.startswith("wl:"), private_cb)
    router.message.register(handle_topup_amount_reply, private_msg, F.text, _is_topup_reply)
    return router
