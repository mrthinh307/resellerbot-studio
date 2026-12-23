import json
from datetime import UTC

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.keyboards import back_button, language_keyboard
from resellerbot_studio.bot.localization import ORDERS_TEXT, catalog_price, language_prompt
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.orders import CustomerOrderService
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

ORDERS_PAGE_SIZE = 8


def _lang(value: str | None) -> str:
    return value if value in SUPPORTED_LANGUAGES else "vi"


def _format_ts(dt) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _decode_delivery_text(raw: str) -> str:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(parsed, dict):
        parts: list[str] = []
        items = parsed.get("items")
        if isinstance(items, list) and items:
            parts.extend(str(item) for item in items if str(item))
        receipt = parsed.get("receipt")
        if receipt:
            parts.append(str(receipt))
        return "\n".join(parts) if parts else raw
    if isinstance(parsed, list):
        return "\n".join(str(item) for item in parsed)
    return str(parsed)


async def orders_list_screen(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    language: str,
    ctx: BotContext,
    page: int = 0,
) -> tuple[str, InlineKeyboardMarkup]:
    lang = _lang(language)
    labels = ORDERS_TEXT[lang]
    safe_page = max(0, page)
    # List projection never decrypts secrets, so a read-only cipher isn't invoked.
    from resellerbot_studio.db.orders import list_customer_orders

    orders, total = await list_customer_orders(
        session_factory,
        scope,
        user_id,
        limit=ORDERS_PAGE_SIZE,
        offset=safe_page * ORDERS_PAGE_SIZE,
    )
    if not orders and safe_page > 0:
        return await orders_list_screen(session_factory, scope, user_id, lang, ctx, page=0)

    lines = [labels["title"]]
    rows: list[list[InlineKeyboardButton]] = []
    if not orders:
        lines.extend(("", labels["empty"]))
    else:
        for order in orders:
            status_label = labels["statuses"].get(order.status, order.status)
            name = order.product_name_vi if lang == "vi" else order.product_name_en
            short_name = name if len(name) <= 18 else f"{name[:17].rstrip()}…"
            btn_label = f"{order.order_code} · {short_name} · {status_label}"
            rows.append(
                [
                    InlineKeyboardButton(
                        text=btn_label,
                        callback_data=f"ord:d:{order.order_code}:{safe_page}",
                    )
                ]
            )
    nav: list[InlineKeyboardButton] = []
    if safe_page > 0:
        nav.append(InlineKeyboardButton(text="◀", callback_data=f"ord:l:{safe_page - 1}"))
    if (safe_page + 1) * ORDERS_PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="▶", callback_data=f"ord:l:{safe_page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([back_button(lang)])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def handle_orders_command(
    message: Message,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    if message.from_user is None or session_factory is None or store_scope is None:
        return
    saved = await users.get_language(message.from_user.id)
    if saved not in SUPPORTED_LANGUAGES:
        await message.answer(language_prompt(bot_context), reply_markup=language_keyboard())
        return
    text, kb = await orders_list_screen(
        session_factory, store_scope, message.from_user.id, saved, bot_context, page=0
    )
    await message.answer(text, reply_markup=kb, parse_mode=None)


async def handle_orders_callback(
    callback: CallbackQuery,
    users: LanguagePreferences,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
    store_scope: StoreScope | None = None,
) -> None:
    lang = _lang(await users.get_language(callback.from_user.id))
    labels = ORDERS_TEXT[lang]
    if session_factory is None or store_scope is None:
        await callback.answer(labels["not_found"], show_alert=True)
        return
    data = callback.data or ""
    if data.startswith("ord:l:"):
        raw_page = data.removeprefix("ord:l:")
        page = int(raw_page) if raw_page.isascii() and raw_page.isdecimal() else 0
        await callback.answer()
        text, kb = await orders_list_screen(
            session_factory, store_scope, callback.from_user.id, lang, bot_context, page=page
        )
        await edit_screen(callback, text, kb)
        return

    if data.startswith("ord:d:"):
        if cipher is None:
            await callback.answer(labels["not_found"], show_alert=True)
            return
        rest = data.removeprefix("ord:d:")
        order_code, _, raw_page = rest.partition(":")
        page = int(raw_page) if raw_page.isascii() and raw_page.isdecimal() else 0
        svc = CustomerOrderService(session_factory, cipher)
        detail = await svc.get_order(store_scope, callback.from_user.id, order_code)
        if detail is None:
            await callback.answer(labels["not_found"], show_alert=True)
            return
        await callback.answer()
        name = detail.product_name_vi if lang == "vi" else detail.product_name_en
        status_label = labels["statuses"].get(detail.status, detail.status)
        total_text = catalog_price(
            lang,
            detail.total_vnd,
            base_currency=detail.base_currency,
            rate=detail.exchange_rate,
        )
        lines = [
            f"{labels['order_code']}: {detail.order_code}",
            f"{labels['product']}: {name}",
            f"{labels['quantity']}: {detail.quantity}",
            f"{labels['total']}: {total_text}",
            f"{labels['status']}: {status_label}",
            f"{labels['payment']}: {detail.payment_channel}",
            f"{labels['created_at']}: {_format_ts(detail.created_at)}",
        ]
        if detail.status == "completed" and detail.delivery_text:
            lines.extend(
                ("", f"{labels['delivery']}:", _decode_delivery_text(detail.delivery_text))
            )
        elif detail.status in {"pending", "processing"}:
            lines.extend(("", labels["pending_note"]))
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=labels["back_orders"], callback_data=f"ord:l:{page}")],
                [back_button(lang)],
            ]
        )
        if isinstance(callback.message, Message):
            await callback.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode=None)
        return

    await callback.answer(labels["not_found"], show_alert=True)


def create_orders_router() -> Router:
    router = Router(name="orders")
    private_cb = F.message.chat.type == ChatType.PRIVATE
    private_msg = F.chat.type == ChatType.PRIVATE
    router.message.register(handle_orders_command, Command("orders"), private_msg)
    router.callback_query.register(handle_orders_callback, F.data.startswith("ord:"), private_cb)
    return router
