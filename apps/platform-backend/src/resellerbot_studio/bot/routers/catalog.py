import html

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.keyboards import (
    CatalogAction,
    CatalogButton,
    catalog_categories_keyboard,
    catalog_products_keyboard,
    language_keyboard,
)
from resellerbot_studio.bot.localization import (
    CATALOG_TEXT,
    CHECKOUT_TEXT,
    INVALID_MENU,
    STORE_DISABLED_TEXT,
    catalog_price,
    language_prompt,
)
from resellerbot_studio.bot.messages import edit_screen
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.checkout import CheckoutError, set_prompt_message_id, start_checkout
from resellerbot_studio.db.inventory import available_count, available_counts_by_product
from resellerbot_studio.db.models import CatalogProduct, Order, SupplierSource
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.checkout import PURCHASE_SUPPORTED_PROVIDERS
from resellerbot_studio.store.money import MAX_QUANTITY
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

PRODUCT_PAGE_SIZE = 8


async def catalog_entry(
    catalog: CatalogRepository,
    language: str,
    category_id: int | None,
    bot_context: BotContext,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> tuple[str, InlineKeyboardMarkup] | None:
    if category_id is None:
        return await _categories_screen(catalog, language, page=0, bot_context=bot_context)
    return await _products_screen(
        catalog,
        language,
        CatalogButton(action=CatalogAction.PRODUCTS, item_id=category_id),
        bot_context=bot_context,
        session_factory=session_factory,
    )


async def handle_catalog_button(
    callback: CallbackQuery,
    users: LanguagePreferences,
    catalog: CatalogRepository,
    callback_data: CatalogButton,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
) -> None:
    language = await users.get_language(callback.from_user.id)
    if not bot_context.has_module("store"):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(STORE_DISABLED_TEXT[resolved], show_alert=True)
        return
    if not bot_context.command_enabled("products") and not any(
        button.action.type in {"store.catalog", "store.category"}
        for inline in (False, True)
        for row in bot_context.menu_rows(inline=inline)
        for button in row
    ):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(INVALID_MENU[resolved], show_alert=True)
        return
    if language is None or language not in SUPPORTED_LANGUAGES:
        await callback.answer()
        await edit_screen(callback, language_prompt(bot_context), language_keyboard())
        return

    if callback_data.action == CatalogAction.PRODUCT:
        await _send_product_details(
            callback,
            catalog,
            language,
            callback_data.item_id,
            bot_context,
            session_factory=session_factory,
            cipher=cipher,
        )
        return

    if callback_data.action == CatalogAction.CATEGORIES:
        screen = await _categories_screen(catalog, language, callback_data.page, bot_context)
    else:
        screen = await _products_screen(
            catalog,
            language,
            callback_data,
            bot_context=bot_context,
            session_factory=session_factory,
        )

    if screen is None:
        await callback.answer(CATALOG_TEXT[language]["unavailable"], show_alert=True)
        return

    await callback.answer()
    await edit_screen(callback, *screen)


async def handle_invalid_catalog_button(
    callback: CallbackQuery, users: LanguagePreferences, bot_context: BotContext
) -> None:
    language = await users.get_language(callback.from_user.id)
    language = language if language in SUPPORTED_LANGUAGES else "en"
    if not bot_context.has_module("store"):
        await callback.answer(STORE_DISABLED_TEXT[language], show_alert=True)
        return
    await callback.answer(CATALOG_TEXT[language]["unavailable"], show_alert=True)


async def _categories_screen(
    catalog: CatalogRepository, language: str, page: int, bot_context: BotContext
) -> tuple[str, InlineKeyboardMarkup]:
    page_size = bot_context.catalog_category_rows * bot_context.catalog_category_columns
    categories = await catalog.list_categories(offset=page * page_size, limit=page_size + 1)
    if not categories and page:
        return await _categories_screen(catalog, language, page=0, bot_context=bot_context)

    labels = CATALOG_TEXT[language]
    text = labels["categories"]
    if not categories:
        text = f"{text}\n\n{labels['empty_categories']}"
    entries = [
        (category.id, category.name_vi if language == "vi" else category.name_en)
        for category in categories[:page_size]
    ]
    keyboard = catalog_categories_keyboard(
        language,
        entries,
        page,
        len(categories) > page_size,
        columns=bot_context.catalog_category_columns,
        colors=bot_context.category_colors,
        stock=await catalog.category_stock([category_id for category_id, _ in entries])
        if bot_context.category_colors.enabled
        else {},
    )
    return text, keyboard


async def _products_screen(
    catalog: CatalogRepository,
    language: str,
    navigation: CatalogButton,
    *,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> tuple[str, InlineKeyboardMarkup] | None:
    category = await catalog.get_category(navigation.item_id)
    if category is None:
        return None

    products = await catalog.list_products(
        category.id,
        offset=navigation.page * PRODUCT_PAGE_SIZE,
        limit=PRODUCT_PAGE_SIZE + 1,
        hide_out_of_stock=not bot_context.show_out_of_stock_products,
    )
    if not products and navigation.page:
        return await _products_screen(
            catalog,
            language,
            navigation.model_copy(update={"page": 0}),
            bot_context=bot_context,
            session_factory=session_factory,
        )

    inv_counts: dict[int, int] = {}
    visible_products = products[:PRODUCT_PAGE_SIZE]
    inv_ids = [p.id for p in visible_products if p.fulfillment_mode == "inventory"]
    if session_factory is not None and inv_ids:
        async with session_factory() as session:
            inv_counts = await available_counts_by_product(session, bot_context.bot_id, inv_ids)

    name = category.name_vi if language == "vi" else category.name_en
    text = f"📂 {name[:120]}"
    if not products:
        text = f"{text}\n\n{CATALOG_TEXT[language]['empty_products']}"
    entries = [
        (
            product.id,
            product.name_vi if language == "vi" else product.name_en,
            product.price_vnd,
            inv_counts.get(product.id, 0)
            if product.fulfillment_mode == "inventory" and session_factory is not None
            else product.stock_quantity,
        )
        for product in visible_products
    ]
    keyboard = catalog_products_keyboard(
        language,
        entries,
        navigation,
        len(products) > PRODUCT_PAGE_SIZE,
        category_name=name,
        base_currency=bot_context.base_currency,
        usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
    )
    return text, keyboard


async def _availability_status(
    product: CatalogProduct,
    bot_context: BotContext,
    session_factory: async_sessionmaker[AsyncSession] | None,
) -> tuple[bool, str | None, int | None]:
    """Return (is_buyable, unavailable_text_key, live_stock_quantity)."""
    mode = product.fulfillment_mode
    live_stock = product.stock_quantity
    if mode == "unconfigured":
        return False, "unavailable_unconfigured", live_stock
    if mode == "inventory":
        if session_factory is not None:
            async with session_factory() as session:
                live_stock = await available_count(session, bot_context.bot_id, product.id)
        if live_stock is not None and live_stock <= 0:
            return False, "unavailable_out_of_stock", live_stock
        return True, None, live_stock
    if mode == "supplier":
        if product.source_id is None:
            return False, "unavailable_unconfigured", live_stock
        if session_factory is not None:
            async with session_factory() as session:
                source = await session.scalar(
                    select(SupplierSource).where(
                        SupplierSource.id == product.source_id,
                        SupplierSource.bot_id == bot_context.bot_id,
                    )
                )
            if source is None or source.status != "connected":
                return False, "unavailable_supplier", live_stock
            if source.provider_type not in PURCHASE_SUPPORTED_PROVIDERS:
                return False, "unavailable_provider", live_stock
        if live_stock is not None and live_stock <= 0:
            return False, "unavailable_out_of_stock", live_stock
        return True, None, live_stock
    if mode == "manual":
        if live_stock is not None and live_stock <= 0:
            return False, "unavailable_out_of_stock", live_stock
        return True, None, live_stock
    return False, "unavailable_unconfigured", live_stock


async def _send_product_details(
    callback: CallbackQuery,
    catalog: CatalogRepository,
    language: str,
    product_id: int,
    bot_context: BotContext,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    cipher: SecretCipher | None = None,
) -> None:
    product = await catalog.get_product(
        product_id, hide_out_of_stock=not bot_context.show_out_of_stock_products
    )
    if product is None:
        await callback.answer(CATALOG_TEXT[language]["unavailable"], show_alert=True)
        return

    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    labels = CATALOG_TEXT[language]
    buyable, reason_key, live_stock = await _availability_status(
        product, bot_context, session_factory
    )
    # Old direct-purchase buttons reported unavailable products with a popup.
    if reason_key and (callback.data or "").startswith("co:start:"):
        await callback.answer(labels[reason_key], show_alert=True)
        return
    await callback.answer()

    if language == "vi":
        name, description = product.name_vi, product.description_vi
    else:
        name, description = product.name_en, product.description_en
    price = catalog_price(
        language,
        product.price_vnd,
        base_currency=bot_context.base_currency,
        rate=bot_context.usd_to_vnd_rate,
    )
    sold_count: int | None = None
    if session_factory is not None:
        async with session_factory() as session:
            sold_val = await session.scalar(
                select(func.coalesce(func.sum(Order.quantity), 0)).where(
                    Order.bot_id == bot_context.bot_id,
                    Order.product_id_snapshot == product.id,
                    Order.status == "completed",
                )
            )
            sold_count = int(sold_val or 0)

    lines = [
        f"📦 <b>{html.escape(name[:120])}</b>",
        f"💵 {html.escape(labels['price'])}: {html.escape(price)}",
    ]
    if live_stock is not None:
        stock_value = labels["out_of_stock"] if live_stock <= 0 else str(live_stock)
        lines.append(f"📦 {html.escape(labels['stock'])}: {html.escape(stock_value)}")
    if sold_count is not None:
        lines.append(f"📊 {html.escape(labels['sold'])}: {sold_count}")

    prompt_line: str | None = None
    draft_info: tuple[StoreScope, str] | None = None
    if (
        buyable
        and bot_context.has_module("store")
        and session_factory is not None
        and cipher is not None
    ):
        user_id = callback.from_user.id
        scope = StoreScope(
            bot_id=bot_context.bot_id,
            tenant_id=bot_context.tenant_id,
            actor_kind="customer",
            actor_id=str(user_id),
        )
        try:
            draft = await start_checkout(
                session_factory,
                scope,
                user_id,
                chat_id=callback.message.chat.id,
                product_id=product.id,
                language=language,
                usd_to_vnd_rate=bot_context.usd_to_vnd_rate,
                initial_step="smart",
            )
            if draft.quantity_fixed is not None:
                max_qty = draft.quantity_fixed
            elif live_stock is not None:
                max_qty = max(1, min(MAX_QUANTITY, int(live_stock)))
            else:
                max_qty = MAX_QUANTITY
            if draft.step == "requirements" and draft.requirements.schema in {
                "slot",
                "slot_chatgpt_business",
            }:
                prompt_line = html.escape(labels["enter_slot_email_prompt"])
            elif draft.step == "requirements" and draft.requirements.schema == "upgrade_account":
                prompt_line = html.escape(
                    labels["enter_account_list_prompt"].format(max_qty=max_qty)
                )
            else:
                prompt_line = html.escape(labels["enter_quantity_prompt"].format(max_qty=max_qty))
            draft_info = (scope, draft.confirmation_id)
        except CheckoutError as exc:
            err_map = CHECKOUT_TEXT[language]["errors"]
            prompt_line = html.escape(err_map.get(exc.code, err_map["default"]))
    elif (
        not buyable and reason_key is not None and (session_factory is not None or live_stock == 0)
    ):
        prompt_line = html.escape(labels[reason_key])

    if description:
        header_len = sum(len(line) + 1 for line in lines)
        footer_len = (len(prompt_line) + 2) if prompt_line else 0
        budget = max(200, min(3000, 3850 - header_len - footer_len))
        escaped_desc = html.escape(description[:budget])
        desc_label = html.escape(labels["description"])
        lines.extend(("", f"<blockquote>💬 {desc_label}:\n{escaped_desc}</blockquote>"))

    if prompt_line:
        lines.extend(("", prompt_line))

    sent = await callback.message.answer(
        "\n".join(lines),
        reply_markup=None,
        parse_mode="HTML",
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    if draft_info is not None and session_factory is not None:
        scope, confirmation_id = draft_info
        await set_prompt_message_id(
            session_factory, scope, callback.from_user.id, confirmation_id, sent.message_id
        )


def create_catalog_router() -> Router:
    router = Router(name="catalog")
    private_chat = F.message.chat.type == ChatType.PRIVATE
    router.callback_query.register(handle_catalog_button, CatalogButton.filter(), private_chat)
    router.callback_query.register(
        handle_invalid_catalog_button, F.data.startswith("catalog:"), private_chat
    )
    return router
