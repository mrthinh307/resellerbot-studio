from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from pydantic import Field

from telebot_studio.bot.localization import (
    ADMIN_TEXT,
    ADMIN_USERNAMES,
    CATALOG_TEXT,
    CHANNEL_USERNAME,
    MENU_LABELS,
    QUICK_MENU_LABELS,
    QUICK_MENU_PLACEHOLDER,
    catalog_price,
)
from telebot_studio.db.models import CatalogCategory

QUICK_MENU_ROWS = (("shop", "support"), ("wallet", "api"), ("warranty",))
QUICK_MENU_DESTINATIONS = {
    labels[destination]: destination
    for labels in QUICK_MENU_LABELS.values()
    for row in QUICK_MENU_ROWS
    for destination in row
}
PRODUCT_SHORTCUT_LABELS = {
    label for label, destination in QUICK_MENU_DESTINATIONS.items() if destination == "shop"
}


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


class AdminButton(CallbackData, prefix="admin"):
    action: AdminAction
    category_id: int = Field(default=0, ge=0, le=2**63 - 1)
    page: int = Field(default=0, ge=0, le=2**31 - 1)
    token: str = ""


def _admin_button(label: str, action: AdminAction, **data: int | str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=label, callback_data=AdminButton(action=action, **data).pack())


def admin_home_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_admin_button(ADMIN_TEXT[language]["categories"], AdminAction.LIST)]]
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
    language: str, categories: list[tuple[int, str]], page: int, has_next: bool
) -> InlineKeyboardMarkup:
    buttons = [
        _catalog_button(
            _short_label(name, 28),
            CatalogButton(action=CatalogAction.PRODUCTS, item_id=category_id, category_page=page),
        )
        for category_id, name in categories
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    navigation = CatalogButton(action=CatalogAction.CATEGORIES, page=page)
    return _catalog_keyboard(language, rows, navigation, has_next)


def catalog_products_keyboard(
    language: str,
    products: list[tuple[int, str, int]],
    navigation: CatalogButton,
    has_next: bool,
) -> InlineKeyboardMarkup:
    rows = [
        [
            _catalog_button(
                f"{_short_label(name, 36)} · {catalog_price(language, price_vnd)}",
                CatalogButton(
                    action=CatalogAction.PRODUCT,
                    item_id=product_id,
                ),
            )
        ]
        for product_id, name, price_vnd in products
    ]
    back = _catalog_button(
        CATALOG_TEXT[language]["back_categories"],
        CatalogButton(action=CatalogAction.CATEGORIES, page=navigation.category_page),
    )
    return _catalog_keyboard(language, rows, navigation, has_next, back)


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


def _catalog_button(text: str, navigation: CatalogButton) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=navigation.pack())


def _short_label(name: str, limit: int) -> str:
    return name if len(name) <= limit else f"{name[: limit - 1].rstrip()}…"


def quick_menu_keyboard(language: str) -> ReplyKeyboardMarkup:
    labels = QUICK_MENU_LABELS[language]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels[destination]) for destination in row]
            for row in QUICK_MENU_ROWS
        ],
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


def main_menu_keyboard(language: str) -> InlineKeyboardMarkup:
    labels = MENU_LABELS[language]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=labels["shop"], callback_data="menu:shop")],
            [
                InlineKeyboardButton(text=labels["profile"], callback_data="menu:profile"),
                InlineKeyboardButton(text=labels["wallet"], callback_data="menu:wallet"),
            ],
            [
                InlineKeyboardButton(text=labels["orders"], callback_data="menu:orders"),
                InlineKeyboardButton(text=labels["warranty"], callback_data="menu:warranty"),
            ],
            [
                InlineKeyboardButton(text=labels["support"], callback_data="menu:support"),
                InlineKeyboardButton(text=labels["api"], callback_data="menu:api"),
            ],
            [
                InlineKeyboardButton(text=labels["language"], callback_data="menu:language"),
                InlineKeyboardButton(
                    text=labels["channel"], url=f"https://t.me/{CHANNEL_USERNAME}"
                ),
            ],
        ]
    )


def menu_page_keyboard(language: str, destination: str) -> InlineKeyboardMarkup:
    rows = []
    if destination in {"support", "warranty"}:
        rows.extend(
            [InlineKeyboardButton(text=f"💬 @{username}", url=f"https://t.me/{username}")]
            for username in ADMIN_USERNAMES
        )
    rows.append([back_button(language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_button(language: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=MENU_LABELS[language]["back"], callback_data="menu:home")
