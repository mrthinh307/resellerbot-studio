import unicodedata
from collections.abc import Sequence
from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from pydantic import Field

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.localization import (
    ADMIN_TEXT,
    CATALOG_TEXT,
    CHANNEL_GATE_TEXT,
    MENU_LABELS,
    QUICK_MENU_PLACEHOLDER,
    catalog_price,
)
from resellerbot_studio.db.models import CatalogCategory
from resellerbot_studio.menu.schemas import CategoryColors, MenuButton


def menu_callback(button: MenuButton, ctx: BotContext) -> str:
    if ctx.menu_version == 0:
        destination = (
            "shop" if button.action.type == "store.catalog" else button.action.type.split(".")[1]
        )
        return f"menu:{destination}"
    return f"mb:{ctx.menu_version}:{button.id}"


def menu_url(button: MenuButton, ctx: BotContext) -> str | None:
    return ctx.channel_url if button.action.type == "core.channel" else button.action.url


def link_keyboard(text: str, url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, url=url)]])


class CatalogAction(StrEnum):
    CATEGORIES = "c"
    PRODUCTS = "l"
    PRODUCT = "p"


class CatalogButton(CallbackData, prefix="catalog"):
    action: CatalogAction
    item_id: int = Field(default=0, ge=0, le=2**63 - 1)
    page: int = Field(default=0, ge=0, le=2**31 - 1)
    category_page: int = Field(default=0, ge=0, le=2**31 - 1)


class AdminAction(StrEnum):
    HOME = "h"
    LIST = "l"
    DETAIL = "d"
    ADD = "a"
    RENAME = "n"
    REORDER = "o"
    PUBLISH = "p"
    HIDE = "x"
    CONFIRM = "y"
    CANCEL = "c"
    MANUAL_LIST = "m"
    MANUAL_DETAIL = "v"
    MANUAL_DELIVER = "f"
    MANUAL_CONFIRM = "k"
    MANUAL_CANCEL = "z"


class AdminButton(CallbackData, prefix="admin"):
    action: AdminAction
    category_id: int = Field(default=0, ge=0, le=2**63 - 1)
    page: int = Field(default=0, ge=0, le=2**31 - 1)
    token: str = ""


def _admin_button(label: str, action: AdminAction, **data: int | str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=label, callback_data=AdminButton(action=action, **data).pack())


def admin_home_keyboard(
    language: str, *, show_manual_delivery: bool = False
) -> InlineKeyboardMarkup:
    rows = [[_admin_button(ADMIN_TEXT[language]["categories"], AdminAction.LIST)]]
    if show_manual_delivery:
        rows.append(
            [_admin_button(ADMIN_TEXT[language]["manual_delivery"], AdminAction.MANUAL_LIST)]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_manual_queue_keyboard(
    language: str,
    orders: Sequence[tuple[int, str, str, int]],
    page: int,
    has_next: bool,
) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    rows: list[list[InlineKeyboardButton]] = []
    for order_id, order_code, product_name, qty in orders:
        label = f"{order_code} · {_short_label(product_name, 20)} x{qty}"
        rows.append(
            [
                _admin_button(
                    label,
                    AdminAction.MANUAL_DETAIL,
                    category_id=order_id,
                    page=page,
                )
            ]
        )
    navigation: list[InlineKeyboardButton] = []
    if page:
        navigation.append(
            _admin_button(
                CATALOG_TEXT[language]["previous"], AdminAction.MANUAL_LIST, page=page - 1
            )
        )
    if has_next:
        navigation.append(
            _admin_button(CATALOG_TEXT[language]["next"], AdminAction.MANUAL_LIST, page=page + 1)
        )
    if navigation:
        rows.append(navigation)
    rows.append([_admin_button(labels["back"], AdminAction.HOME)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_manual_detail_keyboard(language: str, order_id: int, page: int) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _admin_button(
                    labels["manual_deliver_btn"],
                    AdminAction.MANUAL_DELIVER,
                    category_id=order_id,
                    page=page,
                )
            ],
            [_admin_button(labels["back"], AdminAction.MANUAL_LIST, page=page)],
        ]
    )


def admin_manual_confirm_keyboard(language: str, token: str) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _admin_button(
                    labels["manual_confirm_btn"], AdminAction.MANUAL_CONFIRM, token=token
                ),
                _admin_button(labels["cancel"], AdminAction.MANUAL_CANCEL, token=token),
            ]
        ]
    )


def admin_category_list_keyboard(
    language: str, categories: list[CatalogCategory], page: int, has_next: bool
) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    rows = []
    for category in categories:
        icon = "🟢" if category.is_visible else "⚪"
        name = category.name_vi if language == "vi" else category.name_en
        rows.append(
            [
                _admin_button(
                    f"{icon} {_short_label(name, 42)}",
                    AdminAction.DETAIL,
                    category_id=category.id,
                    page=page,
                )
            ]
        )
    navigation = []
    if page:
        navigation.append(
            _admin_button(CATALOG_TEXT[language]["previous"], AdminAction.LIST, page=page - 1)
        )
    if has_next:
        navigation.append(
            _admin_button(CATALOG_TEXT[language]["next"], AdminAction.LIST, page=page + 1)
        )
    if navigation:
        rows.append(navigation)
    rows.extend(
        [
            [_admin_button(labels["add"], AdminAction.ADD, page=page)],
            [_admin_button(labels["back"], AdminAction.HOME)],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_category_keyboard(
    language: str, category: CatalogCategory, page: int
) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    visibility = AdminAction.HIDE if category.is_visible else AdminAction.PUBLISH
    visibility_label = labels["hide"] if category.is_visible else labels["publish"]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _admin_button(
                    labels["rename"], AdminAction.RENAME, category_id=category.id, page=page
                ),
                _admin_button(
                    labels["reorder"], AdminAction.REORDER, category_id=category.id, page=page
                ),
            ],
            [_admin_button(visibility_label, visibility, category_id=category.id, page=page)],
            [_admin_button(labels["back"], AdminAction.LIST, page=page)],
        ]
    )


def admin_confirmation_keyboard(language: str, token: str) -> InlineKeyboardMarkup:
    labels = ADMIN_TEXT[language]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _admin_button(labels["confirm"], AdminAction.CONFIRM, token=token),
                _admin_button(labels["cancel"], AdminAction.CANCEL, token=token),
            ]
        ]
    )


def catalog_categories_keyboard(
    language: str,
    categories: list[tuple[int, str]],
    page: int,
    has_next: bool,
    *,
    columns: int = 2,
    stock: dict[int, bool],
    colors: CategoryColors,
) -> InlineKeyboardMarkup:
    buttons = [
        _catalog_button(
            _short_label(name, 28),
            CatalogButton(action=CatalogAction.PRODUCTS, item_id=category_id, category_page=page),
            style=colors.style(stock.get(category_id)),
        )
        for category_id, name in categories
    ]
    rows = [buttons[index : index + columns] for index in range(0, len(buttons), columns)]
    navigation = CatalogButton(action=CatalogAction.CATEGORIES, page=page)
    return _catalog_keyboard(language, rows, navigation, has_next)


def _leading_icon(text: str) -> str:
    # Category names can start with a multi-codepoint emoji, e.g. "🎞️ Movies".
    token = text.partition(" ")[0]
    if token and unicodedata.category(token[0]) == "So" and not any(c.isalnum() for c in token):
        return token
    return ""


def _format_product_button_label(
    language: str,
    name: str,
    price_vnd: int,
    stock_quantity: int | None,
    *,
    category_icon: str = "",
    base_currency: str = "locale_default",
    usd_to_vnd_rate: int = 25_000,
) -> str:
    price_text = catalog_price(
        language, price_vnd, base_currency=base_currency, rate=usd_to_vnd_rate, compact=True
    )
    name = " ".join(name.split())
    if stock_quantity is not None and stock_quantity <= 0:
        if not name.startswith("❌"):
            name = f"❌ {name}"
    elif category_icon and not _leading_icon(name):
        name = f"{category_icon} {name}"
    label = f"{name} | {price_text}"
    if stock_quantity is not None:
        label += f" | 📦 {max(0, stock_quantity)}"
    return label


def catalog_products_keyboard(
    language: str,
    products: Sequence[tuple[int, str, int] | tuple[int, str, int, int | None]],
    navigation: CatalogButton,
    has_next: bool,
    *,
    category_name: str = "",
    base_currency: str = "locale_default",
    usd_to_vnd_rate: int = 25_000,
) -> InlineKeyboardMarkup:
    rows = []
    category_icon = _leading_icon(category_name)
    for item in products:
        product_id, name, price_vnd = item[0], item[1], item[2]
        stock_quantity = item[3] if len(item) > 3 else None
        rows.append(
            [
                _catalog_button(
                    _format_product_button_label(
                        language,
                        name,
                        price_vnd,
                        stock_quantity,
                        category_icon=category_icon,
                        base_currency=base_currency,
                        usd_to_vnd_rate=usd_to_vnd_rate,
                    ),
                    CatalogButton(
                        action=CatalogAction.PRODUCT,
                        item_id=product_id,
                    ),
                )
            ]
        )
    back = _catalog_button(
        CATALOG_TEXT[language]["back_categories"],
        CatalogButton(action=CatalogAction.CATEGORIES, page=navigation.category_page),
    )
    return _catalog_keyboard(language, rows, navigation, has_next, back)


def product_buy_keyboard(language: str, product_id: int) -> InlineKeyboardMarkup:
    product = CatalogButton(action=CatalogAction.PRODUCT, item_id=product_id)
    return InlineKeyboardMarkup(
        inline_keyboard=[[_catalog_button(CATALOG_TEXT[language]["buy"], product)]]
    )


def _catalog_keyboard(
    language: str,
    rows: list[list[InlineKeyboardButton]],
    navigation: CatalogButton,
    has_next: bool,
    back: InlineKeyboardButton | None = None,
) -> InlineKeyboardMarkup:
    labels = CATALOG_TEXT[language]
    page_buttons = []
    if navigation.page:
        previous_page = navigation.model_copy(update={"page": navigation.page - 1})
        page_buttons.append(_catalog_button(labels["previous"], previous_page))
    if has_next:
        next_page = navigation.model_copy(update={"page": navigation.page + 1})
        page_buttons.append(_catalog_button(labels["next"], next_page))
    if page_buttons:
        rows.append(page_buttons)
    if back is not None:
        rows.append([back])
    rows.append([_catalog_button(labels["refresh"], navigation)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _catalog_button(
    text: str, navigation: CatalogButton, *, style: str | None = None
) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=navigation.pack(), style=style)


def _short_label(name: str, limit: int) -> str:
    return name if len(name) <= limit else f"{name[: limit - 1].rstrip()}…"


def quick_menu_keyboard(
    language: str,
    ctx: BotContext | None = None,
    *,
    show_api_key_button: bool = True,
    store_enabled: bool = True,
) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    if ctx is None:
        ctx = BotContext(
            show_api_key_button=show_api_key_button,
            enabled_modules=("store",) if store_enabled else (),
        )
    keyboard = [
        [KeyboardButton(text=getattr(button.label, language)) for button in row]
        for row in ctx.menu_rows(inline=False)
    ]
    if not keyboard:
        return ReplyKeyboardRemove()
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=QUICK_MENU_PLACEHOLDER[language],
    )


def language_keyboard(back_language: str | None = None) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🇻🇳 Tiếng Việt", callback_data="language:vi"),
            InlineKeyboardButton(text="🇬🇧 English", callback_data="language:en"),
        ]
    ]
    if back_language is not None:
        rows.append([back_button(back_language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu_keyboard(language: str, ctx: BotContext) -> InlineKeyboardMarkup | None:
    rows = []
    for row in ctx.menu_rows(inline=True):
        buttons = []
        for button in row:
            url = menu_url(button, ctx)
            buttons.append(
                InlineKeyboardButton(
                    text=getattr(button.label, language),
                    url=url,
                    callback_data=None if url else menu_callback(button, ctx),
                )
            )
        rows.append(buttons)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def menu_page_keyboard(language: str, destination: str, ctx: BotContext) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if destination in {"support", "warranty"}:
        for handle in ctx.telegram_support_handles:
            rows.append([InlineKeyboardButton(text=f"💬 @{handle}", url=f"https://t.me/{handle}")])
        zalo_phone = ctx.zalo_support_phone
        if zalo_phone:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"📱 Zalo {zalo_phone}", url=f"https://zalo.me/{zalo_phone}"
                    )
                ]
            )
    rows.append([back_button(language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_gate_keyboard(language: str | None, ctx: BotContext) -> InlineKeyboardMarkup:
    if language in ("vi", "en"):
        join_label = CHANNEL_GATE_TEXT[language]["join_button"]
        check_label = CHANNEL_GATE_TEXT[language]["check_button"]
    else:
        join_label = "📣 Tham gia kênh / Join Channel"
        check_label = "✅ Tôi đã tham gia / I've joined"
    rows: list[list[InlineKeyboardButton]] = []
    if ctx.channel_url:
        rows.append([InlineKeyboardButton(text=join_label, url=ctx.channel_url)])
    rows.append([InlineKeyboardButton(text=check_label, callback_data="gate:check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_button(language: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=MENU_LABELS[language]["back"], callback_data="menu:home")
