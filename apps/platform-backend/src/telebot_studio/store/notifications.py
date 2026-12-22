import json
import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from telebot_studio.db.bot_config import normalize_completion_templates
from telebot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    BotWallet,
    Order,
    UserPreference,
)
from telebot_studio.db.store_audit import record_store_audit
from telebot_studio.db.store_jobs import JobOutcome
from telebot_studio.security.secrets import SecretCipher
from telebot_studio.store.money import format_vnd
from telebot_studio.store.scope import StoreScope

logger = logging.getLogger(__name__)

_PLACEHOLDER_RE = re.compile(r"\{(shop|order_code|product|email|phone|target)\}")
_TELEGRAM_MAX_LEN = 4096
_DEFAULT_CHUNK_LIMIT = 3800


class TelegramSender(Protocol):
    async def send_message(self, bot_id: int, chat_id: int, text: str) -> None: ...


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
        items, receipt_text = _decode_delivery_payload(cipher.decrypt(order.delivery_encrypted))
        answers = _decode_answers(cipher, order.answers_encrypted)
        product_name = order.product_name_en if order.locale == "en" else order.product_name_vi

        full_text = render_completion_message(
            templates=templates,
            locale=order.locale,
            shop_name=shop_name,
            order_code=order.order_code,
            product_name=product_name,
            answers=answers,
            delivered_items=items,
            receipt_text=receipt_text,
        )
        chunks = chunk_telegram_text(full_text)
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
            await sender.send_message(scope.bot_id, chat_id, chunks[idx])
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
    if kind not in {"deposit", "refund", "paynow_ok", "paynow_fallback"}:
        return JobOutcome(status="cancelled", error_code="invalid_notification_ref")

    async with session_factory() as session:
        bot = await session.get(BotInstance, scope.bot_id)
        setting = await session.get(BotSetting, scope.bot_id)
        shop_name = (
            (setting.shop_name.strip() if setting and setting.shop_name else "")
            or (bot.name.strip() if bot and bot.name else "")
            or "Digital Store"
        )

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
                    f"[{shop_name}] Deposit credited: +{amount_str}\n"
                    f"Current wallet balance: {bal_str}"
                )
            else:
                text = (
                    f"[{shop_name}] Đã cộng tiền nạp: +{amount_str}\nSố dư ví hiện tại: {bal_str}"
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
            if lang == "en":
                text = (
                    f"[{shop_name}] Order {order.order_code} has been refunded: +{amount_str}\n"
                    f"Current wallet balance: {bal_str}"
                )
            else:
                text = (
                    f"[{shop_name}] Đơn hàng {order.order_code} đã được hoàn tiền: +{amount_str}\n"
                    f"Số dư ví hiện tại: {bal_str}"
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
            product_name = order.product_name_en if lang == "en" else order.product_name_vi
            if lang == "en":
                note = (
                    "Your order is awaiting manual delivery."
                    if order.fulfillment_mode == "manual"
                    else "Your order is being processed automatically."
                )
                text = (
                    f"[{shop_name}] Payment received! Order {order.order_code} placed.\n"
                    f"Product: {product_name} × {order.quantity}\n"
                    f"Total paid: {amount_str}\n"
                    f"Remaining wallet balance: {bal_str}\n\n{note}"
                )
            else:
                note = (
                    "Đơn hàng đang chờ cửa hàng giao thủ công."
                    if order.fulfillment_mode == "manual"
                    else "Đơn hàng đang được xử lý giao tự động."
                )
                text = (
                    f"[{shop_name}] Đã nhận thanh toán! Đơn hàng {order.order_code} đã được tạo.\n"
                    f"Sản phẩm: {product_name} × {order.quantity}\n"
                    f"Tổng thanh toán: {amount_str}\n"
                    f"Số dư ví còn lại: {bal_str}\n\n{note}"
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
                    f"[{shop_name}] Payment received (+{amount_str}) and credited to your wallet.\n"
                    f"However, automatic purchase could not finish because {reason_en}.\n"
                    f"Current wallet balance: {bal_str}\n"
                    "Please reopen the shop to place your order using your wallet balance."
                )
            else:
                text = (
                    f"[{shop_name}] Đã nhận tiền (+{amount_str}) và cộng an toàn vào ví của bạn.\n"
                    f"Tuy nhiên đơn chưa thể tự động tạo vì {reason_vi}.\n"
                    f"Số dư ví hiện tại: {bal_str}\n"
                    "Vui lòng mở lại cửa hàng để đặt lại bằng số dư ví."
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
        shop_name = (
            (setting.shop_name.strip() if setting and setting.shop_name else "")
            or bot.name.strip()
            or "Digital Store"
        )
        owner_chat_id = int(bot.owner_telegram_id)
        amount_str = format_vnd(int(order.total_vnd), "vi")
        product_name = order.product_name_vi or order.product_name_en

        event_labels = {
            "new": "Đơn hàng mới",
            "manual_pending": "Đơn chờ giao thủ công",
            "completed": "Đơn hàng đã hoàn tất",
            "failed_refund": "Đơn lỗi / đã hoàn tiền",
            "reconciliation_needed": "Đơn cần đối soát",
        }
        title = event_labels.get(resolved_event, "Cập nhật đơn hàng")
        lines = [
            f"[{shop_name}] {title}",
            f"Mã đơn: {order.order_code}",
            f"Sản phẩm: {product_name} (x{order.quantity})",
            f"Tổng tiền: {amount_str}",
            f"Chế độ: {order.fulfillment_mode} | Trạng thái: {order.status}",
            f"Khách hàng ID: {order.telegram_user_id}",
        ]
        if order.error_code:
            lines.append(f"Mã lỗi: {order.error_code}")
        text = "\n".join(lines)

    return await _send_safe(sender, scope.bot_id, owner_chat_id, text)


__all__ = [
    "TelegramSender",
    "chunk_telegram_text",
    "deliver_order_telegram",
    "notify_customer_event",
    "notify_owner_event",
    "render_completion_message",
]
