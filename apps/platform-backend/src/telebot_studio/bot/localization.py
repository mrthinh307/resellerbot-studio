from telebot_studio.bot.context import BotContext

INLINE_MENU_PROMPT = {
    "vi": "📌 Vui lòng chọn menu:",
    "en": "📌 Please choose an option:",
}

MENU_LABELS = {
    "vi": {
        "shop": "🛒 Mua hàng",
        "profile": "👤 Hồ sơ",
        "wallet": "💰 Ví",
        "orders": "🗂 Lịch sử mua",
        "warranty": "🎫 Bảo hành",
        "support": "💬 Hỗ trợ",
        "api": "🔗 Liên kết API",
        "language": "🌍 Ngôn ngữ",
        "channel": "📣 Kênh Telegram",
        "back": "⬅️ Quay lại",
    },
    "en": {
        "shop": "🛒 Shop",
        "profile": "👤 Profile",
        "wallet": "💰 Wallet",
        "orders": "🗂 Purchase History",
        "warranty": "🎫 Warranty",
        "support": "💬 Support",
        "api": "🔗 API Access",
        "language": "🌍 Language",
        "channel": "📣 Our Channel",
        "back": "⬅️ Back",
    },
}

QUICK_MENU_LABELS = {
    "vi": {**MENU_LABELS["vi"], "shop": "🛒 Sản phẩm", "api": "🔗 API"},
    "en": {**MENU_LABELS["en"], "shop": "🛒 Products", "api": "🔗 API"},
}

QUICK_MENU_PLACEHOLDER = {"vi": "Chọn mục bên dưới", "en": "Choose an option below"}

COMMAND_DESCRIPTIONS = {
    "vi": {
        "start": "Bắt đầu và mở bàn phím chọn nhanh",
        "menu": "Mở menu chính",
        "products": "Xem sản phẩm",
        "wallet": "Mở ví",
        "support": "Liên hệ hỗ trợ",
        "api": "Xem mục liên kết API",
        "warranty": "Mở hỗ trợ bảo hành",
        "language": "Đổi ngôn ngữ",
    },
    "en": {
        "start": "Start and show quick actions",
        "menu": "Open the main menu",
        "products": "Browse products",
        "wallet": "Open wallet",
        "support": "Contact support",
        "api": "Open API access",
        "warranty": "Get warranty support",
        "language": "Change language",
    },
}

MENU_PAGES = {
    "vi": {
        "wallet": "Tính năng ví đang được chuẩn bị.",
        "orders": "Bạn chưa có đơn hàng nào.",
        "support": "Chọn một admin bên dưới để nhắn tin hỗ trợ.",
        "api": "Tính năng liên kết API đang được chuẩn bị.",
        "warranty": "Chọn một admin bên dưới để hỏi về bảo hành.",
    },
    "en": {
        "wallet": "Wallet is coming soon.",
        "orders": "You have no orders yet.",
        "support": "Choose an admin below to get help.",
        "api": "API access is coming soon.",
        "warranty": "Choose an admin below for help with a warranty.",
    },
}

CATALOG_TEXT = {
    "vi": {
        "categories": "📂 Danh mục sản phẩm",
        "empty_categories": "Chưa có danh mục sản phẩm đang hiển thị.",
        "empty_products": "Danh mục này chưa có sản phẩm đang hiển thị.",
        "price": "Giá niêm yết",
        "stock": "Tồn kho",
        "out_of_stock": "Hết hàng",
        "refresh": "🔄 Cập nhật sản phẩm",
        "previous": "◀ Trang trước",
        "next": "Trang sau ▶",
        "back_categories": "⬅️ Danh mục",
        "unavailable": "Mục này không còn khả dụng. Gửi /products để mở lại cửa hàng.",
    },
    "en": {
        "categories": "📂 Product categories",
        "empty_categories": "No product categories are available yet.",
        "empty_products": "No products are available in this category yet.",
        "price": "List price",
        "stock": "Stock",
        "out_of_stock": "Out of stock",
        "refresh": "🔄 Refresh products",
        "previous": "◀ Previous",
        "next": "Next ▶",
        "back_categories": "⬅️ Categories",
        "unavailable": "This item is unavailable. Send /products to reopen the shop.",
    },
}

CHANGE_LANGUAGE_TEXT = {
    "vi": "🌍 Chọn ngôn ngữ của bạn",
    "en": "🌍 Choose your language",
}

LANGUAGE_NAMES = {"vi": "Tiếng Việt", "en": "English"}

PROFILE_DETAILS = {
    "vi": "Tên: {name}\nTelegram: {username}\nNgôn ngữ: {language}",
    "en": "Name: {name}\nTelegram: {username}\nLanguage: {language}",
}

NO_TELEGRAM_USERNAME = {"vi": "Chưa đặt username", "en": "No username set"}

INVALID_MENU = {
    "vi": "Mục này không còn khả dụng. Gửi /start để mở lại menu.",
    "en": "This option is unavailable. Send /start to reopen the menu.",
}

COMMAND_DISABLED_TEXT = {
    "vi": "Chức năng này chưa được bật. Gửi /menu để xem các mục hiện có.",
    "en": "This feature is not enabled. Send /menu to see available options.",
}

INVALID_LANGUAGE = {
    "vi": "Ngôn ngữ này chưa được hỗ trợ.",
    "en": "That language isn't available.",
}


API_DISABLED_TEXT = {
    "vi": "Tính năng liên kết API hiện đang tắt cho cửa hàng này.",
    "en": "API access is currently disabled for this store.",
}

STORE_DISABLED_TEXT = {
    "vi": "Mô-đun cửa hàng hiện đang tắt cho bot này.",
    "en": "The store module is currently disabled for this bot.",
}

CHANNEL_GATE_TEXT = {
    "vi": {
        "prompt": "📣 Vui lòng tham gia kênh {channel} để sử dụng {shop}.",
        "join_button": "📣 Tham gia kênh",
        "check_button": "✅ Tôi đã tham gia",
        "still_not_joined": "Bạn chưa tham gia kênh. Vui lòng tham gia trước khi kiểm tra lại.",
        "verified": "✅ Đã xác nhận tham gia kênh!",
    },
    "en": {
        "prompt": "📣 Please join {channel} to use {shop}.",
        "join_button": "📣 Join Channel",
        "check_button": "✅ I've joined",
        "still_not_joined": "You haven't joined the channel yet. Please join first, then try again.",
        "verified": "✅ Channel membership verified!",
    },
}


def language_prompt(ctx: BotContext) -> str:
    lines = [f"⚡ {ctx.display_name}"]
    tagline = ctx.tagline.strip()
    if tagline:
        lines.append(tagline)
    channel_label = ctx.channel_display_label
    if channel_label:
        lines.append(f"📣 Channel: {channel_label}")
    handles = ctx.telegram_support_handles
    if handles:
        formatted = " • ".join(f"@{handle}" for handle in handles)
        lines.append(f"👑 Support: {formatted}")
    zalo_phone = ctx.zalo_support_phone
    if zalo_phone:
        lines.append(f"📱 Zalo: {zalo_phone}")
    return "\n".join(lines) + "\n\n🌍 Chọn ngôn ngữ / Select your language"


def main_menu_text(language: str, ctx: BotContext) -> str:
    name = ctx.display_name
    if language == "vi":
        greeting = f"⚡ Chào mừng đến với {name}!"
    else:
        greeting = f"⚡ Welcome to {name}!"
    tagline = ctx.tagline.strip()
    return f"{greeting}\n\n{tagline}" if tagline else greeting


def inline_menu_text(language: str, ctx: BotContext) -> str:
    if ctx.menu_version > 0:
        return INLINE_MENU_PROMPT[language]
    return f"{main_menu_text(language, ctx)}\n\n{INLINE_MENU_PROMPT[language]}"


def support_page_text(language: str, ctx: BotContext, destination: str) -> str:
    custom = ctx.custom_support_message.strip()
    if custom:
        body = custom
    elif ctx.telegram_support_handles or ctx.zalo_support_phone:
        if destination == "warranty":
            body = (
                "Chọn kênh hỗ trợ bên dưới để hỏi về bảo hành."
                if language == "vi"
                else "Choose a support channel below for help with a warranty."
            )
        else:
            body = (
                "Chọn kênh hỗ trợ bên dưới để nhắn tin với cửa hàng."
                if language == "vi"
                else "Choose a support channel below to contact the shop."
            )
    else:
        body = (
            "Thông tin hỗ trợ chưa được cấu hình."
            if language == "vi"
            else "Support contacts are not configured yet."
        )

    zalo_phone = ctx.zalo_support_phone
    if zalo_phone and zalo_phone not in body:
        body = f"{body}\n\n📱 Zalo: {zalo_phone}"
    return body


def channel_gate_text(language: str | None, ctx: BotContext) -> str:
    channel_label = ctx.channel_display_label or (
        str(ctx.channel_gate_target) if ctx.channel_gate_target is not None else ""
    )
    if language in ("vi", "en"):
        return CHANNEL_GATE_TEXT[language]["prompt"].format(
            channel=channel_label, shop=ctx.display_name
        )
    vi_prompt = CHANNEL_GATE_TEXT["vi"]["prompt"].format(
        channel=channel_label, shop=ctx.display_name
    )
    en_prompt = CHANNEL_GATE_TEXT["en"]["prompt"].format(
        channel=channel_label, shop=ctx.display_name
    )
    return f"{vi_prompt}\n{en_prompt}"


def invalid_language_text(language: str) -> str:
    return INVALID_LANGUAGE[language]


def catalog_price(language: str, price_vnd: int) -> str:
    amount = f"{price_vnd:,}"
    return f"{amount.replace(',', '.')} VND" if language == "vi" else f"{amount} VND"


def profile_text(language: str, name: str, username: str | None) -> str:
    return PROFILE_DETAILS[language].format(
        name=name,
        username=f"@{username}" if username else NO_TELEGRAM_USERNAME[language],
        language=LANGUAGE_NAMES[language],
    )


ADMIN_TEXT = {
    "vi": {
        "home": "⚙️ Quản trị cửa hàng",
        "categories": "Danh mục",
        "category_list": "📁 Danh mục · 🟢 Đang hiển thị · ⚪ Đang ẩn",
        "empty": "Chưa có danh mục trên trang này.",
        "add": "Thêm danh mục",
        "back": "⬅️ Quay lại",
        "rename": "Sửa tên",
        "reorder": "Đổi thứ tự",
        "publish": "Công khai",
        "hide": "Ẩn",
        "visible": "Đang hiển thị",
        "hidden": "Đang ẩn",
        "name_vi": "Tên tiếng Việt",
        "name_en": "Tên tiếng Anh",
        "sort_order": "Thứ tự hiển thị",
        "status": "Trạng thái",
        "prompt_vi": "Nhập tên tiếng Việt của danh mục.",
        "prompt_en": "Nhập tên tiếng Anh của danh mục.",
        "prompt_order": "Nhập thứ tự hiển thị từ 0 đến 2.147.483.647. Số nhỏ hiện trước.",
        "prompt_help": "Trả lời tin nhắn này hoặc dùng /cancel để hủy.",
        "invalid_name": "Tên phải có từ 1 đến 120 ký tự.",
        "invalid_order": "Thứ tự phải là số nguyên từ 0 đến 2.147.483.647.",
        "preview": "Kiểm tra thay đổi trước khi lưu",
        "hide_note": "Sản phẩm trong danh mục này cũng sẽ ẩn khỏi giao diện khách.",
        "confirm": "Xác nhận",
        "cancel": "Hủy",
        "cancelled": "Đã hủy thay đổi.",
        "saved": "Đã lưu danh mục.",
        "expired": "Thao tác đã hết hiệu lực. Mở lại /admin để tiếp tục.",
        "missing": "Không tìm thấy danh mục.",
        "save_failed": "Chưa lưu được thay đổi. Bạn có thể bấm Xác nhận để thử lại.",
    },
    "en": {
        "home": "⚙️ Store Admin",
        "categories": "Categories",
        "category_list": "📁 Categories · 🟢 Visible · ⚪ Hidden",
        "empty": "There are no categories on this page.",
        "add": "Add category",
        "back": "⬅️ Back",
        "rename": "Edit names",
        "reorder": "Change order",
        "publish": "Publish",
        "hide": "Hide",
        "visible": "Visible",
        "hidden": "Hidden",
        "name_vi": "Vietnamese name",
        "name_en": "English name",
        "sort_order": "Display order",
        "status": "Status",
        "prompt_vi": "Enter the Vietnamese category name.",
        "prompt_en": "Enter the English category name.",
        "prompt_order": "Enter a display order from 0 to 2,147,483,647. Lower numbers appear first.",
        "prompt_help": "Reply to this message or use /cancel to stop.",
        "invalid_name": "The name must be 1 to 120 characters long.",
        "invalid_order": "The order must be an integer from 0 to 2,147,483,647.",
        "preview": "Review the change before saving",
        "hide_note": "Customers will also stop seeing the products in this category.",
        "confirm": "Confirm",
        "cancel": "Cancel",
        "cancelled": "Change cancelled.",
        "saved": "Category saved.",
        "expired": "This action has expired. Open /admin to continue.",
        "missing": "The category could not be found.",
        "save_failed": "The change could not be saved. Press Confirm to retry.",
    },
}
