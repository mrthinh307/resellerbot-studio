import html
import json
import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.db.bot_config import normalize_completion_templates
from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    BotWallet,
    Order,
    UserPreference,
    WalletTopup,
)
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import JobOutcome
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.money import format_vnd
from resellerbot_studio.store.scope import StoreScope

logger = logging.getLogger(__name__)

_PLACEHOLDER_RE = re.compile(r"\{(shop|order_code|product|email|phone|target)\}")
_TELEGRAM_MAX_LEN = 4096
_DEFAULT_CHUNK_LIMIT = 3800


class TelegramSender(Protocol):
    async def send_message(
        self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
    ) -> None: ...


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_locale(locale: str | None) -> str:
    return "en" if locale == "en" else "vi"


def _select_template_key(answers: dict[str, Any] | None) -> str | None:
    if not answers:
        return None
    if answers.get("email") or answers.get("customer_email"):
        return "email"
    if answers.get("phone"):
        return "phone"
    if answers.get("target") or answers.get("customer_accounts"):
        return "custom"
    return None


def _extract_placeholder_values(
    *,
    shop_name: str,
    order_code: str,
    product_name: str,
    answers: dict[str, Any] | None,
) -> dict[str, str]:
    ans = answers or {}
    email = str(ans.get("email") or ans.get("customer_email") or "")
    phone = str(ans.get("phone") or "")
    target = str(ans.get("target") or "")
    if not target and isinstance(ans.get("customer_accounts"), list):
        target = ", ".join(str(x) for x in ans["customer_accounts"])
    if not target:
        target = email or phone
    return {
        "shop": shop_name,
        "order_code": order_code,
        "product": product_name,
        "email": email,
        "phone": phone,
        "target": target,
    }


def support_contact_line(lang: str, support_handles: Sequence[str]) -> str:
    if support_handles:
        contacts = " • ".join(f"@{handle}" for handle in support_handles)
        return (
            f"💬 Need help or have questions? Contact: {contacts}"
            if lang == "en"
            else f"💬 Cần hỗ trợ hoặc giải đáp thắc mắc? Liên hệ: {contacts}"
        )
    return (
        "💬 Need help or have questions? Please open Support from the bot menu."
        if lang == "en"
        else "💬 Cần hỗ trợ hoặc giải đáp thắc mắc? Vui lòng bấm mục Hỗ trợ trong menu của bot."
    )


def _split_escaped_blockquote_chunks(
    label_html: str,
    raw_body: str,
    *,
    body_limit: int,
) -> list[str]:
    wrapper_len = len(f"<blockquote>{label_html}\n</blockquote>")
    max_escaped = max(32, body_limit - wrapper_len)
    parts: list[str] = []
    remaining_lines = raw_body.splitlines() or [""]
    current_lines: list[str] = []
    current_len = 0

    def _flush() -> None:
        nonlocal current_lines, current_len
        if current_lines:
            joined = "\n".join(current_lines)
            parts.append(f"<blockquote>{label_html}\n{joined}</blockquote>")
            current_lines = []
            current_len = 0

    for line in remaining_lines:
        escaped_line = html.escape(line, quote=False)
        if len(escaped_line) > max_escaped:
            _flush()
            chunk_chars: list[str] = []
            chunk_len = 0
            for ch in line:
                esc_ch = html.escape(ch, quote=False)
                if chunk_chars and chunk_len + len(esc_ch) > max_escaped:
                    parts.append(f"<blockquote>{label_html}\n{''.join(chunk_chars)}</blockquote>")
                    chunk_chars = []
                    chunk_len = 0
                chunk_chars.append(esc_ch)
                chunk_len += len(esc_ch)
            if chunk_chars:
                parts.append(f"<blockquote>{label_html}\n{''.join(chunk_chars)}</blockquote>")
            continue

        added_len = len(escaped_line) + (1 if current_lines else 0)
        if current_lines and current_len + added_len > max_escaped:
            _flush()
        current_lines.append(escaped_line)
        current_len += len(escaped_line) + (1 if len(current_lines) > 1 else 0)

    _flush()
    return parts


def render_completion_html_chunks(
    *,
    templates: dict[str, dict[str, str]] | None,
    locale: str,
    shop_name: str,
    order_code: str,
    product_name: str,
    answers: dict[str, Any] | None,
    delivered_items: Sequence[str] | None,
    receipt_text: str | None,
    support_handles: Sequence[str] = (),
    limit: int = _DEFAULT_CHUNK_LIMIT,
) -> list[str]:
    """Render an HTML order completion message with <pre><code> blocks and balanced chunks."""
    lang = _normalize_locale(locale)
    template_key = _select_template_key(answers)
    normalized = normalize_completion_templates(templates)

    if template_key is not None:
        template = normalized[template_key][lang]
        values = _extract_placeholder_values(
            shop_name=shop_name,
            order_code=order_code,
            product_name=product_name,
            answers=answers,
        )
        raw_header = _PLACEHOLDER_RE.sub(lambda match: values.get(match.group(1), ""), template)
        header_html = html.escape(raw_header.strip(), quote=False)
    elif lang == "en":
        header_html = (
            "<b>✅ Order Completed</b>\n\n"
            f"🆔 Order code: <code>{html.escape(order_code, quote=False)}</code>\n"
            f"🛍 Product: {html.escape(product_name, quote=False)}"
        )
    else:
        header_html = (
            "<b>✅ Đơn hàng đã hoàn tất</b>\n\n"
            f"🆔 Mã đơn: <code>{html.escape(order_code, quote=False)}</code>\n"
            f"🛍 Sản phẩm: {html.escape(product_name, quote=False)}"
        )

    footer_html = html.escape(support_contact_line(lang, support_handles), quote=False)
    safe_limit = max(128, min(_TELEGRAM_MAX_LEN, int(limit)))
    reserve = 10  # Covers "[999/999]\n"
    section_blocks: list[str] = []

    items = [str(item) for item in (delivered_items or ()) if str(item)]
    items_label = "📦 Delivered items:" if lang == "en" else "📦 Sản phẩm bàn giao:"
    receipt_label = "📋 Delivery details:" if lang == "en" else "📋 Thông tin bàn giao:"
    if items:
        escaped_items = html.escape("\n".join(items), quote=False)
        section_blocks.append(f"<blockquote>{items_label}\n{escaped_items}</blockquote>")
    if receipt_text:
        escaped_receipt = html.escape(receipt_text, quote=False)
        section_blocks.append(f"<blockquote>{receipt_label}\n{escaped_receipt}</blockquote>")

    single = "\n\n".join([header_html, *section_blocks, footer_html])
    if len(single) <= safe_limit:
        return [single]

    split_sections: list[str] = []
    block_budget = max(128, safe_limit - reserve - len(footer_html) - 2)
    if items:
        split_sections.extend(
            _split_escaped_blockquote_chunks(items_label, "\n".join(items), body_limit=block_budget)
        )
    if receipt_text:
        split_sections.extend(
            _split_escaped_blockquote_chunks(receipt_label, receipt_text, body_limit=block_budget)
        )
    if not split_sections:
        return chunk_telegram_text(single, limit=safe_limit)

    pages: list[str] = []
    if len(header_html) + 2 + len(split_sections[0]) <= safe_limit - reserve:
        current = f"{header_html}\n\n{split_sections[0]}"
    else:
        pages.append(header_html)
        current = split_sections[0]

    for block in split_sections[1:]:
        if len(current) + 2 + len(block) <= safe_limit - reserve:
            current = f"{current}\n\n{block}"
        else:
            pages.append(current)
            current = block
    if len(current) + 2 + len(footer_html) <= safe_limit - reserve:
        pages.append(f"{current}\n\n{footer_html}")
    else:
        pages.append(current)
        pages.append(footer_html)

    if len(pages) == 1 and len(pages[0]) <= safe_limit:
        return pages
    return [f"[{idx}/{len(pages)}]\n{page}" for idx, page in enumerate(pages, start=1)]


def render_completion_message(
    *,
    templates: dict[str, dict[str, str]] | None,
    locale: str,
    shop_name: str,
    order_code: str,
    product_name: str,
    answers: dict[str, Any] | None,
    delivered_items: Sequence[str] | None,
    receipt_text: str | None,
) -> str:
    """Safely render a plain-text order completion message with no format() injection."""
    lang = _normalize_locale(locale)
    template_key = _select_template_key(answers)
    normalized = normalize_completion_templates(templates)

    parts: list[str] = []
    if template_key is not None:
        template = normalized[template_key][lang]
        values = _extract_placeholder_values(
            shop_name=shop_name,
            order_code=order_code,
            product_name=product_name,
            answers=answers,
        )
        # Single-pass regex replace prevents attribute access and recursive substitution.
        header = _PLACEHOLDER_RE.sub(lambda match: values.get(match.group(1), ""), template)
        parts.append(header.strip())
    elif lang == "en":
        parts.append(f"Order {order_code} at {shop_name} is complete!\nProduct: {product_name}")
    else:
        parts.append(
            f"Đơn hàng {order_code} tại {shop_name} đã hoàn tất!\nSản phẩm: {product_name}"
        )

    items = [str(item) for item in (delivered_items or ()) if str(item)]
    if items:
        label = "Delivered items:" if lang == "en" else "Sản phẩm bàn giao:"
        parts.append(f"{label}\n" + "\n".join(items))
    if receipt_text:
        label = "Details:" if lang == "en" else "Thông tin bàn giao:"
        parts.append(f"{label}\n{receipt_text}")

    return "\n\n".join(parts)


def _split_body(text: str, body_limit: int) -> list[str]:
    if body_limit < 1:
        body_limit = 1
    chunks: list[str] = []
    remaining = text
    while len(remaining) > body_limit:
        cut = remaining.rfind("\n", 0, body_limit + 1)
        if cut <= 0:
            cut = remaining.rfind(" ", 0, body_limit + 1)
        if cut <= 0:
            cut = body_limit
        chunk = remaining[:cut].rstrip("\n")
        if not chunk:
            chunk = remaining[:body_limit]
            cut = body_limit
        chunks.append(chunk)
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def chunk_telegram_text(text: str, limit: int = _DEFAULT_CHUNK_LIMIT) -> list[str]:
    """Split text into Telegram-safe plain text chunks with [i/N] prefixes when multi-part."""
    safe_limit = max(32, min(_TELEGRAM_MAX_LEN, int(limit)))
    if len(text) <= safe_limit:
        return [text]

    header_reserve = 10  # Covers up to "[999/999]\n"
    raw_chunks = _split_body(text, safe_limit - header_reserve)
    if len(raw_chunks) == 1 and len(raw_chunks[0]) <= safe_limit:
        return raw_chunks

    max_prefix_len = len(f"[{len(raw_chunks)}/{len(raw_chunks)}]\n")
    if max_prefix_len > header_reserve:
        raw_chunks = _split_body(text, safe_limit - max_prefix_len)

    total = len(raw_chunks)
    if total == 1:
        return raw_chunks
    return [f"[{idx}/{total}]\n{chunk}" for idx, chunk in enumerate(raw_chunks, start=1)]


def _decode_delivery_payload(raw: str) -> tuple[list[str], str | None]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return [], raw
    if isinstance(parsed, dict):
        raw_items = parsed.get("items")
        items = [str(item) for item in raw_items] if isinstance(raw_items, list) else []
        receipt = parsed.get("receipt")
        receipt_text = str(receipt) if receipt is not None and str(receipt) else None
        return items, receipt_text
    if isinstance(parsed, list):
        return [str(item) for item in parsed], None
    return [], str(parsed)


def _decode_answers(cipher: SecretCipher, encrypted: str | None) -> dict[str, Any] | None:
    if not encrypted:
        return None
    try:
        parsed = json.loads(cipher.decrypt(encrypted))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_int_suffix(value: str) -> int | None:
    cleaned = value.strip()
    if cleaned.isascii() and cleaned.isdecimal():
        num = int(cleaned)
        return num if num > 0 else None
    return None


async def deliver_order_telegram(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    sender: TelegramSender,
    scope: StoreScope,
    order_id: int,
    *,
    now: datetime | None = None,
) -> JobOutcome:
    """Deliver a completed order to the customer in Telegram chunks with partial resume."""
    current_time = _utc_now(now)
    async with session_factory.begin() as session:
        order = await session.scalar(
            select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
        )
        if order is None:
            return JobOutcome(status="cancelled", error_code="order_not_found")
        if order.status != "completed":
            return JobOutcome(status="cancelled", error_code=f"order_{order.status}")
        if order.delivery_status == "sent":
            return JobOutcome(status="completed")
        if not order.delivery_encrypted:
            order.delivery_status = "failed"
            order.updated_at = current_time
            return JobOutcome(status="needs_attention", error_code="missing_delivery_content")

        bot = await session.get(BotInstance, scope.bot_id)
        setting = await session.get(BotSetting, scope.bot_id)
        shop_name = (
            (setting.shop_name.strip() if setting and setting.shop_name else "")
            or (bot.name.strip() if bot and bot.name else "")
            or "Digital Store"
        )
        templates = setting.completion_templates if setting is not None else None
        support_handles = (
            BotContext(
                bot_id=scope.bot_id, telegram_support=setting.telegram_support
            ).telegram_support_handles
            if setting is not None
            else ()
        )
        items, receipt_text = _decode_delivery_payload(cipher.decrypt(order.delivery_encrypted))
        answers = _decode_answers(cipher, order.answers_encrypted)
        product_name = order.product_name_en if order.locale == "en" else order.product_name_vi

        chunks = render_completion_html_chunks(
            templates=templates,
            locale=order.locale,
            shop_name=shop_name,
            order_code=order.order_code,
            product_name=product_name,
            answers=answers,
            delivered_items=items,
            receipt_text=receipt_text,
            support_handles=support_handles,
        )
        total = len(chunks)
        start_idx = int(order.delivery_parts_sent) if order.delivery_parts_total == total else 0
        if start_idx >= total:
            order.delivery_status = "sent"
            order.updated_at = current_time
            return JobOutcome(status="completed")

        chat_id = int(order.telegram_user_id)
        order.delivery_status = "sending"
        order.delivery_parts_total = total
        order.delivery_parts_sent = start_idx
        order.updated_at = current_time

    for idx in range(start_idx, total):
        try:
            await sender.send_message(scope.bot_id, chat_id, chunks[idx], parse_mode="HTML")
        except TelegramForbiddenError:
            async with session_factory.begin() as session:
                order = await session.scalar(
                    select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
                )
                if order is not None and order.status == "completed":
                    order.delivery_status = "failed"
                    order.updated_at = _utc_now(now)
                    await record_store_audit(
                        session,
                        scope,
                        action="order_delivery_failed",
                        entity_type="order",
                        entity_id=order.id,
                        reason_code="telegram_forbidden",
                    )
            return JobOutcome(status="needs_attention", error_code="telegram_forbidden")
        except TelegramRetryAfter as exc:
            async with session_factory.begin() as session:
                order = await session.scalar(
                    select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
                )
                if order is not None and order.status == "completed":
                    order.delivery_status = "pending"
                    order.updated_at = _utc_now(now)
            return JobOutcome(
                status="retry",
                error_code="telegram_retry_after",
                retry_after_seconds=float(exc.retry_after),
            )
        except Exception as exc:
            async with session_factory.begin() as session:
                order = await session.scalar(
                    select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
                )
                if order is not None and order.status == "completed":
                    order.delivery_status = "pending"
                    order.updated_at = _utc_now(now)
            return JobOutcome(status="retry", error_code=type(exc).__name__[:64])

        # Persist progress after each delivered chunk so retries never duplicate sent parts.
        async with session_factory.begin() as session:
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            if order is None or order.status != "completed":
                return JobOutcome(status="cancelled", error_code="order_state_changed")
            order.delivery_parts_sent = idx + 1
            order.updated_at = _utc_now(now)

    async with session_factory.begin() as session:
        order = await session.scalar(
            select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
        )
        if order is not None and order.status == "completed":
            order.delivery_status = "sent"
            order.delivery_parts_sent = total
            order.delivery_parts_total = total
            order.updated_at = _utc_now(now)
    return JobOutcome(status="completed")


async def _send_safe(sender: TelegramSender, bot_id: int, chat_id: int, text: str) -> JobOutcome:
    try:
        await sender.send_message(bot_id, chat_id, text)
    except TelegramForbiddenError:
        return JobOutcome(status="needs_attention", error_code="telegram_forbidden")
    except TelegramRetryAfter as exc:
        return JobOutcome(
            status="retry",
            error_code="telegram_retry_after",
            retry_after_seconds=float(exc.retry_after),
        )
    except Exception as exc:
        return JobOutcome(status="retry", error_code=type(exc).__name__[:64])
    return JobOutcome(status="completed")


async def notify_customer_event(
    session_factory: async_sessionmaker[AsyncSession],
    sender: TelegramSender,
    scope: StoreScope,
    ref_id: str,
    *,
    now: datetime | None = None,
) -> JobOutcome:
    """Send customer-facing deposit, refund, or pay-now notifications in the customer's locale."""
    del now
    parts = ref_id.strip().split(":", 2)
    kind = parts[0] if parts else ""
    if kind not in {"deposit", "refund", "paynow_ok", "paynow_fallback", "topup_expired"}:
        return JobOutcome(status="cancelled", error_code="invalid_notification_ref")

    async with session_factory() as session:
        if kind == "deposit":
            target_id = _parse_int_suffix(parts[1]) if len(parts) == 2 else None
            if target_id is None:
                return JobOutcome(status="cancelled", error_code="invalid_notification_ref")
            event = await session.scalar(
                select(BankEvent).where(BankEvent.bot_id == scope.bot_id, BankEvent.id == target_id)
            )
            if event is None or event.status != "credited" or event.matched_user_id is None:
                return JobOutcome(status="cancelled", error_code="deposit_event_not_found")
            chat_id = int(event.matched_user_id)
            pref = await session.get(UserPreference, (scope.bot_id, chat_id))
            wallet = await session.get(BotWallet, (scope.bot_id, chat_id))
            lang = _normalize_locale(pref.language if pref else None)
            amount_str = format_vnd(int(event.amount_vnd), lang)
            bal_str = format_vnd(int(wallet.balance_vnd if wallet else 0), lang)
            if lang == "en":
                text = (
                    "✅ Deposit Successful\n\n"
                    f"➕ Amount credited: +{amount_str}\n"
                    f"💳 Current balance: {bal_str}"
                )
            else:
                text = (
                    "✅ Nạp tiền thành công\n\n"
                    f"➕ Số tiền cộng: +{amount_str}\n"
                    f"💳 Số dư ví hiện tại: {bal_str}"
                )
        elif kind == "refund":
            target_id = _parse_int_suffix(parts[1]) if len(parts) == 2 else None
            if target_id is None:
                return JobOutcome(status="cancelled", error_code="invalid_notification_ref")
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == target_id)
            )
            if order is None:
                return JobOutcome(status="cancelled", error_code="order_not_found")
            chat_id = int(order.telegram_user_id)
            pref = await session.get(UserPreference, (scope.bot_id, chat_id))
            wallet = await session.get(BotWallet, (scope.bot_id, chat_id))
            lang = _normalize_locale(pref.language if pref else order.locale)
            amount_str = format_vnd(int(order.total_vnd), lang)
            bal_str = format_vnd(int(wallet.balance_vnd if wallet else 0), lang)
            product_name = order.product_name_en if lang == "en" else order.product_name_vi
            if lang == "en":
                text = (
                    "↩️ Order Refunded\n\n"
                    f"🆔 Order code: {order.order_code}\n"
                    f"🛍 Product: {product_name} × {order.quantity}\n"
                    f"➕ Amount refunded: +{amount_str}\n"
                    f"💳 Current balance: {bal_str}"
                )
            else:
                text = (
                    "↩️ Hoàn tiền đơn hàng\n\n"
                    f"🆔 Mã đơn: {order.order_code}\n"
                    f"🛍 Sản phẩm: {product_name} × {order.quantity}\n"
                    f"➕ Số tiền hoàn: +{amount_str}\n"
                    f"💳 Số dư ví hiện tại: {bal_str}"
                )
        elif kind == "paynow_ok":
            order_id = _parse_int_suffix(parts[1]) if len(parts) == 3 else None
            if order_id is None:
                return JobOutcome(status="cancelled", error_code="invalid_notification_ref")
            order = await session.scalar(
                select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
            )
            if order is None:
                return JobOutcome(status="cancelled", error_code="order_not_found")
            chat_id = int(order.telegram_user_id)
            pref = await session.get(UserPreference, (scope.bot_id, chat_id))
            wallet = await session.get(BotWallet, (scope.bot_id, chat_id))
            lang = _normalize_locale(pref.language if pref else order.locale)
            amount_str = format_vnd(int(order.total_vnd), lang)
            bal_str = format_vnd(int(wallet.balance_vnd if wallet else 0), lang)
            setting = await session.get(BotSetting, scope.bot_id)
            handles = (
                BotContext(
                    bot_id=scope.bot_id, telegram_support=setting.telegram_support
                ).telegram_support_handles
                if setting is not None
                else ()
            )
            support_line = support_contact_line(lang, handles)
            product_name = order.product_name_en if lang == "en" else order.product_name_vi
            if lang == "en":
                note = (
                    "🕒 Your order is awaiting manual delivery by our team. "
                    "You will be notified as soon as it is ready."
                    if order.fulfillment_mode == "manual"
                    else "⚡ Your order is being processed and will be delivered "
                    "automatically shortly."
                )
                text = (
                    "✅ Payment Successful\n\n"
                    f"🆔 Order code: {order.order_code}\n"
                    f"🛍 Product: {product_name} × {order.quantity}\n"
                    f"💰 Total paid: {amount_str}\n"
                    f"💳 Remaining balance: {bal_str}\n\n"
                    f"{note}\n"
                    f"{support_line}"
                )
            else:
                note = (
                    "🕒 Đơn hàng đang chờ cửa hàng xử lý và giao thủ công. "
                    "Bạn sẽ nhận được thông báo ngay khi hoàn tất."
                    if order.fulfillment_mode == "manual"
                    else "⚡ Đơn hàng đang được hệ thống xử lý và sẽ tự động gửi cho bạn ngay."
                )
                text = (
                    "✅ Thanh toán thành công\n\n"
                    f"🆔 Mã đơn: {order.order_code}\n"
                    f"🛍 Sản phẩm: {product_name} × {order.quantity}\n"
                    f"💰 Tổng thanh toán: {amount_str}\n"
                    f"💳 Số dư ví còn lại: {bal_str}\n\n"
                    f"{note}\n"
                    f"{support_line}"
                )
        elif kind == "topup_expired":
            target_id = _parse_int_suffix(parts[1]) if len(parts) == 2 else None
            if target_id is None:
                return JobOutcome(status="cancelled", error_code="invalid_notification_ref")
            topup = await session.scalar(
                select(WalletTopup).where(
                    WalletTopup.bot_id == scope.bot_id,
                    WalletTopup.id == target_id,
                )
            )
            if topup is None or topup.status != "expired":
                return JobOutcome(status="cancelled", error_code="topup_not_found")
            chat_id = int(topup.telegram_user_id)
            pref = await session.get(UserPreference, (scope.bot_id, chat_id))
            lang = _normalize_locale(pref.language if pref else None)
            created_at = _utc_now(topup.created_at)
            expires_at = _utc_now(topup.expires_at)
            minutes = max(1, round((expires_at - created_at).total_seconds() / 60))
            is_paynow = topup.request_key.startswith("paynow:")
            if lang == "en":
                text = (
                    f"⏳ Order {topup.full_code} exceeded {minutes} minutes without payment "
                    "and has been cancelled."
                    if is_paynow
                    else f"⏳ Wallet top-up {topup.full_code} exceeded {minutes} minutes "
                    "without payment and has been cancelled."
                )
            else:
                text = (
                    f"⏳ Đơn hàng {topup.full_code} đã quá {minutes} phút chưa thanh toán "
                    "và đã bị hủy."
                    if is_paynow
                    else f"⏳ Yêu cầu nạp ví {topup.full_code} đã quá {minutes} phút chưa thanh "
                    "toán và đã bị hủy."
                )
        else:
            event_id = _parse_int_suffix(parts[1]) if len(parts) >= 2 else None
            err_code = parts[2] if len(parts) >= 3 else "default"
            if event_id is None:
                return JobOutcome(status="cancelled", error_code="invalid_notification_ref")
            event = await session.scalar(
                select(BankEvent).where(BankEvent.bot_id == scope.bot_id, BankEvent.id == event_id)
            )
            if event is None or event.status != "credited" or event.matched_user_id is None:
                return JobOutcome(status="cancelled", error_code="deposit_event_not_found")
            chat_id = int(event.matched_user_id)
            pref = await session.get(UserPreference, (scope.bot_id, chat_id))
            wallet = await session.get(BotWallet, (scope.bot_id, chat_id))
            lang = _normalize_locale(pref.language if pref else None)
            amount_str = format_vnd(int(event.amount_vnd), lang)
            bal_str = format_vnd(int(wallet.balance_vnd if wallet else 0), lang)
            reason_vi = {
                "out_of_stock": "sản phẩm vừa hết hàng",
                "insufficient_inventory": "kho không đủ số lượng",
                "price_changed": "giá sản phẩm vừa thay đổi",
                "product_not_found": "sản phẩm không còn khả dụng",
                "supplier_unavailable": "nguồn cung tạm ngưng",
            }.get(err_code, "không thể tự động hoàn tất đơn")
            reason_en = {
                "out_of_stock": "the product is out of stock",
                "insufficient_inventory": "inventory is insufficient",
                "price_changed": "the product price changed",
                "product_not_found": "the product is no longer available",
                "supplier_unavailable": "the supplier is unavailable",
            }.get(err_code, "the order could not be completed automatically")
            if lang == "en":
                text = (
                    "⚠️ Automatic Order Could Not Be Completed\n\n"
                    f"➕ Safely credited to wallet: +{amount_str}\n"
                    f"💳 Current balance: {bal_str}\n"
                    f"📌 Reason: {reason_en}\n\n"
                    "👉 Please reopen the shop to place your order using your wallet balance."
                )
            else:
                text = (
                    "⚠️ Chưa thể tạo đơn tự động\n\n"
                    f"➕ Đã cộng an toàn vào ví: +{amount_str}\n"
                    f"💳 Số dư ví hiện tại: {bal_str}\n"
                    f"📌 Lý do: {reason_vi}\n\n"
                    "👉 Vui lòng mở lại cửa hàng để đặt lại bằng số dư ví."
                )

    return await _send_safe(sender, scope.bot_id, chat_id, text)


def _infer_owner_event(order: Order, dedup_key: str | None) -> str:
    if dedup_key:
        parts = dedup_key.split(":")
        candidate = parts[-1] if parts else ""
        if candidate in {
            "new",
            "manual_pending",
            "completed",
            "failed_refund",
            "reconciliation_needed",
        }:
            return candidate
        if candidate in {"source_changed", "rejected"}:
            return "reconciliation_needed" if candidate == "source_changed" else "failed_refund"
    if order.needs_reconciliation:
        return "reconciliation_needed"
    if order.status == "completed":
        return "completed"
    if order.status in {"refunded", "failed"}:
        return "failed_refund"
    if order.fulfillment_mode == "manual":
        return "manual_pending"
    return "new"


async def notify_owner_event(
    session_factory: async_sessionmaker[AsyncSession],
    sender: TelegramSender,
    scope: StoreScope,
    ref_id: str,
    *,
    dedup_key: str | None = None,
    now: datetime | None = None,
) -> JobOutcome:
    """Send a secret-free order alert to the bot owner when enabled and configured."""
    del now
    cleaned_ref = ref_id.strip()
    if ":" in cleaned_ref:
        event_kind, _, raw_id = cleaned_ref.partition(":")
        order_id = _parse_int_suffix(raw_id)
    else:
        event_kind = ""
        order_id = _parse_int_suffix(cleaned_ref)

    if order_id is None:
        return JobOutcome(status="cancelled", error_code="invalid_owner_alert_ref")

    async with session_factory() as session:
        bot = await session.get(BotInstance, scope.bot_id)
        if bot is None:
            return JobOutcome(status="cancelled", error_code="bot_not_found")
        setting = await session.get(BotSetting, scope.bot_id)
        alerts_enabled = True if setting is None else bool(setting.owner_order_alerts)
        if not alerts_enabled:
            return JobOutcome(status="completed")
        if bot.owner_telegram_id is None:
            logger.info(
                "Owner order alert skipped (missing owner_telegram_id) bot_id=%s ref=%s",
                scope.bot_id,
                cleaned_ref,
            )
            return JobOutcome(status="completed")

        order = await session.scalar(
            select(Order).where(Order.bot_id == scope.bot_id, Order.id == order_id)
        )
        if order is None:
            return JobOutcome(status="cancelled", error_code="order_not_found")

        resolved_event = event_kind or _infer_owner_event(order, dedup_key)
        owner_chat_id = int(bot.owner_telegram_id)
        amount_str = format_vnd(int(order.total_vnd), "vi")
        product_name = order.product_name_vi or order.product_name_en

        event_labels = {
            "new": "🆕 Đơn hàng mới",
            "manual_pending": "📦 Đơn hàng chờ giao thủ công",
            "completed": "✅ Đơn hàng đã hoàn tất",
            "failed_refund": "⚠️ Đơn lỗi / đã hoàn tiền",
            "reconciliation_needed": "🔍 Đơn cần đối soát",
        }
        mode_labels = {
            "manual": "Giao thủ công",
            "inventory": "Kho tự quản",
            "supplier": "Nguồn cung tự động",
            "unconfigured": "Chưa cấu hình",
        }
        status_labels = {
            "pending": "Chờ xử lý ⏳",
            "processing": "Đang xử lý 🔄",
            "completed": "Hoàn tất ✅",
            "failed": "Thất bại ❌",
            "refunded": "Đã hoàn tiền ↩️",
        }
        title = event_labels.get(resolved_event, "📋 Cập nhật đơn hàng")
        mode_text = mode_labels.get(order.fulfillment_mode, order.fulfillment_mode)
        status_text = status_labels.get(order.status, order.status.replace("_", " ").title())
        lines = [
            title,
            "",
            f"🆔 Mã đơn: {order.order_code}",
            f"🛍 Sản phẩm: {product_name} × {order.quantity}",
            f"💰 Tổng tiền: {amount_str}",
            f"🚚 Hình thức: {mode_text}",
            f"📊 Trạng thái: {status_text}",
            f"👤 Khách hàng ID: {order.telegram_user_id}",
        ]
        if order.error_code:
            lines.append(f"⚠️ Mã lỗi: {order.error_code}")
        if resolved_event == "manual_pending":
            lines.extend(["", "👉 Vui lòng vào /admin hoặc Web quản trị để bàn giao đơn."])
        elif resolved_event == "reconciliation_needed":
            lines.extend(["", "👉 Vui lòng kiểm tra đối soát trong Web quản trị trước khi xử lý."])
        text = "\n".join(lines)

    return await _send_safe(sender, scope.bot_id, owner_chat_id, text)


__all__ = [
    "TelegramSender",
    "chunk_telegram_text",
    "deliver_order_telegram",
    "notify_customer_event",
    "notify_owner_event",
    "render_completion_html_chunks",
    "render_completion_message",
    "support_contact_line",
]
