from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from telebot_studio.bot.context import BotContext
from telebot_studio.bot.keyboards import (
    PRODUCT_SHORTCUT_LABELS,
    CatalogAction,
    CatalogButton,
    catalog_categories_keyboard,
    catalog_products_keyboard,
    language_keyboard,
)
from telebot_studio.bot.localization import (
    CATALOG_TEXT,
    STORE_DISABLED_TEXT,
    catalog_price,
    language_prompt,
)
from telebot_studio.bot.messages import edit_screen
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences

PAGE_SIZE = 8


async def open_catalog(
    message: Message,
    users: LanguagePreferences,
    catalog: CatalogRepository,
    bot_context: BotContext,
) -> None:
    if message.from_user is None:
        return
    language = await users.get_language(message.from_user.id)
    if not bot_context.has_module("store"):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await message.answer(STORE_DISABLED_TEXT[resolved])
        return
    await _send_catalog_entry(message, catalog, language, bot_context)


async def open_catalog_from_menu(
    callback: CallbackQuery,
    users: LanguagePreferences,
    catalog: CatalogRepository,
    bot_context: BotContext,
) -> None:
    language = await users.get_language(callback.from_user.id)
    if not bot_context.has_module("store"):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(STORE_DISABLED_TEXT[resolved], show_alert=True)
        return
    await callback.answer()
    if isinstance(callback.message, Message):
        await _send_catalog_entry(callback.message, catalog, language, bot_context)


async def _send_catalog_entry(
    message: Message,
    catalog: CatalogRepository,
    language: str | None,
    bot_context: BotContext,
) -> None:
    if language is None or language not in SUPPORTED_LANGUAGES:
        await message.answer(language_prompt(bot_context), reply_markup=language_keyboard())
        return

    text, keyboard = await _categories_screen(catalog, language, page=0)
    await message.answer(text, reply_markup=keyboard)


async def handle_catalog_button(
    callback: CallbackQuery,
    users: LanguagePreferences,
    catalog: CatalogRepository,
    callback_data: CatalogButton,
    bot_context: BotContext,
) -> None:
    language = await users.get_language(callback.from_user.id)
    if not bot_context.has_module("store"):
        resolved = language if language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(STORE_DISABLED_TEXT[resolved], show_alert=True)
        return
    if language is None or language not in SUPPORTED_LANGUAGES:
        await callback.answer()
        await edit_screen(callback, language_prompt(bot_context), language_keyboard())
        return

    if callback_data.action == CatalogAction.PRODUCT:
        await _send_product_details(callback, catalog, language, callback_data.item_id)
        return

    if callback_data.action == CatalogAction.CATEGORIES:
        screen = await _categories_screen(catalog, language, callback_data.page)
    else:
        screen = await _products_screen(catalog, language, callback_data)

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
    catalog: CatalogRepository, language: str, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    categories = await catalog.list_categories(offset=page * PAGE_SIZE, limit=PAGE_SIZE + 1)
    if not categories and page:
        return await _categories_screen(catalog, language, page=0)

    labels = CATALOG_TEXT[language]
    text = labels["categories"]
    if not categories:
        text = f"{text}\n\n{labels['empty_categories']}"
    entries = [
        (category.id, category.name_vi if language == "vi" else category.name_en)
        for category in categories[:PAGE_SIZE]
    ]
    keyboard = catalog_categories_keyboard(language, entries, page, len(categories) > PAGE_SIZE)
    return text, keyboard


async def _products_screen(
    catalog: CatalogRepository, language: str, navigation: CatalogButton
) -> tuple[str, InlineKeyboardMarkup] | None:
    category = await catalog.get_category(navigation.item_id)
    if category is None:
        return None

    products = await catalog.list_products(
        category.id, offset=navigation.page * PAGE_SIZE, limit=PAGE_SIZE + 1
    )
    if not products and navigation.page:
        return await _products_screen(catalog, language, navigation.model_copy(update={"page": 0}))

    name = category.name_vi if language == "vi" else category.name_en
    text = f"📂 {name[:120]}"
    if not products:
        text = f"{text}\n\n{CATALOG_TEXT[language]['empty_products']}"
    entries = [
        (
            product.id,
            product.name_vi if language == "vi" else product.name_en,
            product.price_vnd,
            product.stock_quantity,
        )
        for product in products[:PAGE_SIZE]
    ]
    keyboard = catalog_products_keyboard(language, entries, navigation, len(products) > PAGE_SIZE)
    return text, keyboard


async def _send_product_details(
    callback: CallbackQuery, catalog: CatalogRepository, language: str, product_id: int
) -> None:
    product = await catalog.get_product(product_id)
    if product is None:
        await callback.answer(CATALOG_TEXT[language]["unavailable"], show_alert=True)
        return

    await callback.answer()
    if not isinstance(callback.message, Message):
        return

    if language == "vi":
        name, description = product.name_vi, product.description_vi
    else:
        name, description = product.name_en, product.description_en
    labels = CATALOG_TEXT[language]
    price = catalog_price(language, product.price_vnd)
    lines = [
        f"📦 {name[:120]}",
        f"{labels['price']}: {price}",
    ]
    if product.stock_quantity is not None:
        stock_value = (
            labels["out_of_stock"] if product.stock_quantity <= 0 else str(product.stock_quantity)
        )
        lines.append(f"{labels['stock']}: {stock_value}")
    text = "\n".join(lines)
    if description:
        text = f"{text}\n\n{description[:3000]}"
    await callback.message.answer(text)


def create_catalog_router() -> Router:
    router = Router(name="catalog")
    router.message.register(open_catalog, Command("products"), F.chat.type == ChatType.PRIVATE)
    router.message.register(
        open_catalog, F.text.in_(PRODUCT_SHORTCUT_LABELS), F.chat.type == ChatType.PRIVATE
    )
    private_chat = F.message.chat.type == ChatType.PRIVATE
    router.callback_query.register(open_catalog_from_menu, F.data == "menu:shop", private_chat)
    router.callback_query.register(handle_catalog_button, CatalogButton.filter(), private_chat)
    router.callback_query.register(
        handle_invalid_catalog_button, F.data.startswith("catalog:"), private_chat
    )
    return router
