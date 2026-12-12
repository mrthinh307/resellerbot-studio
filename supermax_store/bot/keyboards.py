from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from supermax_store.bot.localization import ADMIN_USERNAMES, CHANNEL_USERNAME, MENU_LABELS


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
            [
                InlineKeyboardButton(text=labels["shop"], callback_data="menu:shop"),
                InlineKeyboardButton(text=labels["wallet"], callback_data="menu:wallet"),
            ],
            [
                InlineKeyboardButton(text=labels["orders"], callback_data="menu:orders"),
                InlineKeyboardButton(text=labels["support"], callback_data="menu:support"),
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
    if destination == "support":
        rows.extend(
            [InlineKeyboardButton(text=f"@{username}", url=f"https://t.me/{username}")]
            for username in ADMIN_USERNAMES
        )
    rows.append([back_button(language)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_button(language: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=MENU_LABELS[language]["back"], callback_data="menu:home")
