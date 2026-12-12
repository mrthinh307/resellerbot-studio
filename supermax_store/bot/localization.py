CHANNEL_USERNAME = "mmo_ai_free_today"
ADMIN_USERNAMES = ("josverstappen0203", "maxverstappen3007")

LANGUAGE_PROMPT = (
    "🏎️ TU TU TU DU! MAX VERSTAPPEN! 🏁🦁\n\n"
    "⚡ SUPER MAX STORE\n"
    "🤖 Tài khoản AI • Công cụ MMO • Sản phẩm số\n"
    "🧰 AI Accounts • MMO Tools • Digital Products\n"
    f"📢 Telegram Channel: @{CHANNEL_USERNAME}\n"
    f"👑 Admins: @{ADMIN_USERNAMES[0]} • @{ADMIN_USERNAMES[1]}\n\n"
    "🌐 Chọn ngôn ngữ / Select your language"
)

MENU_TEXT = {
    "vi": ("🏎️ Chào mừng đến với SUPER MAX STORE!\n\n🛒 Tài khoản AI • Công cụ MMO • Sản phẩm số"),
    "en": ("🏎️ Welcome to SUPER MAX STORE!\n\n🛒 AI Accounts • MMO Tools • Digital Products"),
}

MENU_LABELS = {
    "vi": {
        "shop": "🛒 Cửa hàng",
        "wallet": "💰 Ví của tôi",
        "orders": "📦 Đơn hàng",
        "support": "💬 Hỗ trợ",
        "language": "🌐 Ngôn ngữ",
        "channel": "📢 Kênh Telegram",
        "back": "⬅️ Quay lại",
    },
    "en": {
        "shop": "🛒 Shop",
        "wallet": "💰 Wallet",
        "orders": "📦 My Orders",
        "support": "💬 Support",
        "language": "🌐 Language",
        "channel": "📢 Our Channel",
        "back": "⬅️ Back",
    },
}

MENU_PAGES = {
    "vi": {
        "shop": "Danh mục sản phẩm đang được chuẩn bị.",
        "wallet": "Tính năng ví đang được chuẩn bị.",
        "orders": "Bạn chưa có đơn hàng nào.",
        "support": "Chọn một admin bên dưới để nhắn tin hỗ trợ.",
    },
    "en": {
        "shop": "The product catalog is coming soon.",
        "wallet": "Wallet is coming soon.",
        "orders": "You have no orders yet.",
        "support": "Choose an admin below to get help.",
    },
}

CHANGE_LANGUAGE_TEXT = {
    "vi": "🌐 Chọn ngôn ngữ của bạn",
    "en": "🌐 Choose your language",
}

INVALID_MENU = {
    "vi": "Mục này không còn khả dụng. Gửi /start để mở lại menu.",
    "en": "This option is unavailable. Send /start to reopen the menu.",
}

INVALID_LANGUAGE = {
    "vi": "Ngôn ngữ này chưa được hỗ trợ.",
    "en": "That language isn't available.",
}


def language_prompt() -> str:
    return LANGUAGE_PROMPT


def main_menu_text(language: str) -> str:
    return MENU_TEXT[language]


def invalid_language_text(language: str) -> str:
    return INVALID_LANGUAGE[language]
