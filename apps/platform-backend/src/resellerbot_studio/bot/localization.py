from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.store.money import format_money_display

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
        "price": "Giá",
        "stock": "Tồn kho",
        "sold": "Đã bán",
        "description": "Mô tả",
        "added": "Thêm",
        "current_stock": "Tồn kho hiện tại",
        "unlimited": "Không giới hạn",
        "enter_quantity_prompt": "✏️ Vui lòng nhập số lượng muốn mua (1-{max_qty}):",
        "enter_slot_email_prompt": "📩 Vui lòng nhập email để nhận slot:\n\nVí dụ:\nuser@gmail.com",
        "enter_account_list_prompt": (
            "📩 Vui lòng nhập tài khoản/email cần nâng cấp (mỗi dòng 1 tài khoản).\n"
            "💡 Số lượng sẽ được tính tự động theo số dòng bạn nhập (tối đa {max_qty}).\n\n"
            "Ví dụ:\nuser1@gmail.com\nuser2@gmail.com"
        ),
        "out_of_stock": "Hết hàng",
        "buy": "🛒 Mua ngay",
        "unavailable_unconfigured": "⚠️ Sản phẩm này chưa được cấu hình giao hàng.",
        "unavailable_provider": "⚠️ Nguồn cung của sản phẩm này chưa hỗ trợ mua tự động.",
        "unavailable_supplier": "⚠️ Nguồn cung hiện tạm ngưng.",
        "unavailable_out_of_stock": "⚠️ Sản phẩm hiện đã hết hàng.",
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
        "price": "Price",
        "stock": "Stock",
        "sold": "Sold",
        "description": "Description",
        "added": "Added",
        "current_stock": "Current stock",
        "unlimited": "Unlimited",
        "enter_quantity_prompt": "✏️ Please enter the quantity you want to buy (1-{max_qty}):",
        "enter_slot_email_prompt": (
            "📩 Please enter your email to receive the slot:\n\nExample:\nuser@gmail.com"
        ),
        "enter_account_list_prompt": (
            "📩 Please enter the accounts/emails to upgrade (one per line).\n"
            "💡 Quantity will be calculated automatically from the number of lines "
            "(max {max_qty}).\n\nExample:\nuser1@gmail.com\nuser2@gmail.com"
        ),
        "out_of_stock": "Out of stock",
        "buy": "🛒 Buy now",
        "unavailable_unconfigured": "⚠️ This product is not configured for delivery yet.",
        "unavailable_provider": "⚠️ Automated purchase is not yet supported for this supplier.",
        "unavailable_supplier": "⚠️ Supplier source is currently unavailable.",
        "unavailable_out_of_stock": "⚠️ This product is currently out of stock.",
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


def catalog_price(
    language: str,
    price_vnd: int,
    *,
    base_currency: str = "locale_default",
    rate: int = 25_000,
    compact: bool = False,
) -> str:
    return format_money_display(price_vnd, language, base_currency, rate, compact=compact)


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
        "manual_delivery": "📦 Giao thủ công",
        "manual_queue_title": "📦 Đơn chờ giao thủ công",
        "manual_empty": "Không có đơn hàng nào chờ giao thủ công.",
        "manual_deliver_btn": "📤 Giao hàng",
        "manual_confirm_btn": "✅ Xác nhận gửi",
        "manual_target": "Thông tin khách",
        "manual_prompt": (
            "Nhập nội dung bàn giao cho đơn {code}.\nTrả lời tin nhắn này hoặc dùng /cancel để hủy."
        ),
        "manual_preview": (
            "Kiểm tra trước khi gửi bàn giao\n"
            "Mã đơn: {code}\n"
            "Độ dài nội dung: {length} ký tự ({lines} dòng)\n"
            "Bấm Xác nhận gửi để hoàn tất và chuyển cho khách."
        ),
        "manual_done": "✅ Đã ghi nhận bàn giao cho đơn {code}. Hệ thống sẽ gửi tới khách hàng.",
        "manual_conflict": "Đơn hàng đã thay đổi trạng thái hoặc phiên bản. Vui lòng mở lại danh sách.",
        "manual_missing": "Không tìm thấy đơn hàng thủ công này.",
        "manual_invalid": "Nội dung bàn giao không hợp lệ hoặc vượt quá giới hạn.",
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
        "manual_delivery": "📦 Manual Delivery",
        "manual_queue_title": "📦 Manual Delivery Queue",
        "manual_empty": "No orders are awaiting manual delivery.",
        "manual_deliver_btn": "📤 Deliver",
        "manual_confirm_btn": "✅ Confirm send",
        "manual_target": "Customer target",
        "manual_prompt": (
            "Enter delivery content for order {code}.\n"
            "Reply to this message or use /cancel to stop."
        ),
        "manual_preview": (
            "Review before sending delivery\n"
            "Order: {code}\n"
            "Content length: {length} chars ({lines} lines)\n"
            "Press Confirm send to complete and deliver to customer."
        ),
        "manual_done": "✅ Delivery recorded for order {code}. It will be sent to the customer.",
        "manual_conflict": "Order state or version changed. Please reopen the queue.",
        "manual_missing": "Manual order not found.",
        "manual_invalid": "Invalid delivery content or content exceeds size limit.",
    },
}

WALLET_TEXT = {
    "vi": {
        "title": "💰 Ví của bạn",
        "balance": "Số dư hiện tại",
        "deposit_code": "Mã nạp tiền",
        "topup_btn": "➕ Nạp tiền",
        "new_topup_btn": "➕ Tạo yêu cầu mới",
        "history_btn": "📜 Lịch sử ví",
        "check_status_btn": "🔄 Kiểm tra trạng thái",
        "back_wallet": "⬅️ Ví",
        "history_title": "📜 Lịch sử giao dịch ví",
        "history_empty": "Chưa có giao dịch nào.",
        "topup_prompt_tag": "💰 Nạp tiền vào ví",
        "topup_prompt_body": (
            "Nhập số tiền VND muốn nạp (số nguyên dương, ví dụ: 50000).\n"
            "Trả lời tin nhắn này để tạo hướng dẫn chuyển khoản."
        ),
        "invalid_amount": "Vui lòng nhập số nguyên dương VND hợp lệ (ví dụ: 50000).",
        "topup_header": "🏦 Hướng dẫn chuyển khoản nạp ví",
        "bank_code": "Ngân hàng",
        "account_number": "Số tài khoản",
        "account_name": "Chủ tài khoản",
        "amount": "Số tiền chính xác",
        "transfer_code": "Nội dung chuyển khoản",
        "expires_at": "Hết hạn lúc",
        "expires_in": "Hết hạn sau {minutes} phút",
        "expired": "Đã hết hạn",
        "topup_note": (
            "✅ Số dư sẽ được tự động cộng sau khi hệ thống nhận được chuyển khoản "
            "đúng số tiền và nội dung."
        ),
        "status_label": "Trạng thái",
        "topup_not_found": "Không tìm thấy yêu cầu nạp tiền.",
        "topup_status_msg": "📌 Mã: {code}\n📊 Trạng thái: {status}\n💰 Số tiền: {amount}",
        "kind_deposit": "Nạp tiền",
        "kind_purchase": "Mua hàng",
        "kind_refund": "Hoàn tiền",
        "kind_adjustment": "Điều chỉnh",
        "errors": {
            "store_module_disabled": "Mô-đun cửa hàng hiện đang tắt cho bot này.",
            "bot_not_active": "Bot hiện tạm ngưng nhận yêu cầu nạp tiền mới.",
            "bank_topup_disabled": "Cửa hàng chưa bật hoặc chưa cấu hình nạp tiền ngân hàng.",
            "invalid_amount": "Số tiền nạp phải là số nguyên dương VND hợp lệ.",
            "default": "Không thể tạo yêu cầu nạp tiền lúc này. Vui lòng thử lại sau.",
        },
    },
    "en": {
        "title": "💰 Your Wallet",
        "balance": "Current balance",
        "deposit_code": "Deposit code",
        "topup_btn": "➕ Top Up",
        "new_topup_btn": "➕ New top-up",
        "history_btn": "📜 History",
        "check_status_btn": "🔄 Check status",
        "back_wallet": "⬅️ Wallet",
        "history_title": "📜 Wallet Transaction History",
        "history_empty": "No transactions yet.",
        "topup_prompt_tag": "💰 Wallet Top Up",
        "topup_prompt_body": (
            "Enter the VND amount to top up (positive integer, e.g. 50000).\n"
            "Reply to this message to create bank transfer instructions."
        ),
        "invalid_amount": "Please enter a valid positive integer VND amount (e.g. 50000).",
        "topup_header": "🏦 Bank Transfer Top-Up Instructions",
        "bank_code": "Bank",
        "account_number": "Account number",
        "account_name": "Account name",
        "amount": "Exact amount",
        "transfer_code": "Transfer memo",
        "expires_at": "Expires at",
        "expires_in": "Expires in {minutes} min",
        "expired": "Expired",
        "topup_note": (
            "✅ Your balance will be credited automatically once the transfer with "
            "the exact amount and memo is received."
        ),
        "status_label": "Status",
        "topup_not_found": "Top-up request not found.",
        "topup_status_msg": "📌 Code: {code}\n📊 Status: {status}\n💰 Amount: {amount}",
        "kind_deposit": "Deposit",
        "kind_purchase": "Purchase",
        "kind_refund": "Refund",
        "kind_adjustment": "Adjustment",
        "errors": {
            "store_module_disabled": "The store module is currently disabled for this bot.",
            "bot_not_active": "This bot is not currently accepting new top-ups.",
            "bank_topup_disabled": "Bank transfer top-ups are not configured or enabled.",
            "invalid_amount": "Top-up amount must be a valid positive integer VND amount.",
            "default": "Could not create a top-up request right now. Please try again later.",
        },
    },
}

CHECKOUT_TEXT = {
    "vi": {
        "retired_quantity_buttons": "Vui lòng bấm Mua ngay hoặc chọn lại sản phẩm để nhập thông tin.",
        "product": "Sản phẩm",
        "quantity": "Số lượng",
        "total": "Tổng thanh toán",
        "subtotal": "Thành tiền",
        "current_balance": "Số dư ví hiện tại",
        "choose_payment": "Vui lòng chọn phương thức thanh toán:",
        "confirm_free_order": "Đơn hàng miễn phí — bấm Xác nhận để hoàn tất:",
        "confirm_btn": "✅ Xác nhận mua",
        "confirm_free_btn": "✅ Xác nhận",
        "pay_wallet_btn": "💰 Thanh toán qua ví",
        "pay_now_btn": "💵 Thanh toán ngay",
        "pay_now_note": (
            "✅ Sau khi chuyển khoản đúng số tiền và nội dung, hệ thống sẽ tự động "
            "thanh toán và xử lý đơn hàng ngay cho bạn."
        ),
        "invalid_quantity_range": (
            "Số lượng không hợp lệ. Vui lòng nhập số nguyên từ {min_qty} đến {max_qty} "
            "(hoặc gửi /cancel để hủy)."
        ),
        "cancel_btn": "❌ Hủy",
        "cancelled": "Đã hủy phiên đặt hàng.",
        "confirm_title": "📊 Xác nhận đơn hàng",
        "inputs_label": "Thông tin nhận hàng",
        "order_created": "✅ Đặt hàng thành công",
        "order_code": "Mã đơn",
        "balance_after": "Số dư còn lại",
        "delivery_auto": (
            "⚡ Đơn hàng đang được hệ thống xử lý và sẽ tự động gửi cho bạn ngay. "
            "Bạn có thể xem lại trong mục Lịch sử mua."
        ),
        "delivery_manual": (
            "🕒 Đơn hàng đang chờ cửa hàng xử lý và giao thủ công. "
            "Bạn sẽ nhận được thông báo ngay khi hoàn tất."
        ),
        "delivery_completed": "✅ Đơn hàng đã hoàn tất!",
        "replayed_note": "(Đơn hàng đã được ghi nhận trước đó.)",
        "prompt_help": "Trả lời tin nhắn này hoặc gửi /cancel để hủy.",
        "field_prompts": {
            "email": "Nhập địa chỉ email nhận hàng.",
            "phone": "Nhập số điện thoại liên hệ.",
            "target": "Nhập thông tin tài khoản/đích nhận hàng.",
            "account_list": "Nhập đúng {qty} tài khoản (mỗi dòng một tài khoản, không trùng lặp).",
            "slot_months": "Chọn thời hạn gói:",
        },
        "errors": {
            "insufficient_balance": "Số dư ví VND không đủ để thanh toán đơn hàng này.",
            "out_of_stock": "Sản phẩm đã hết hàng hoặc không đủ số lượng.",
            "insufficient_inventory": "Kho hàng không đủ số lượng bạn chọn.",
            "price_changed": "Giá sản phẩm vừa thay đổi. Vui lòng tạo lại đơn hàng.",
            "session_expired": "Phiên đặt hàng đã hết hạn. Vui lòng chọn lại sản phẩm.",
            "quote_expired": "Báo giá đã hết hạn. Vui lòng chọn lại sản phẩm.",
            "session_not_draft": "Phiên đặt hàng không còn hiệu lực.",
            "session_conflict": "Báo giá đã thay đổi. Vui lòng mở lại sản phẩm.",
            "session_not_found": "Không tìm thấy phiên đặt hàng hợp lệ.",
            "product_unconfigured": "Sản phẩm chưa được cấu hình giao hàng.",
            "product_not_found": "Sản phẩm không còn khả dụng.",
            "supplier_unavailable": "Nguồn cung hiện tạm ngưng.",
            "supplier_purchase_unsupported": "Nguồn cung này chưa hỗ trợ mua tự động.",
            "unsupported_purchase_requirements": "Sản phẩm có yêu cầu đầu vào chưa được hỗ trợ.",
            "invalid_requirement_answer": "Thông tin bạn nhập chưa hợp lệ. Vui lòng kiểm tra lại.",
            "source_changed": "Cấu hình nguồn hàng đã thay đổi. Vui lòng tạo lại đơn hàng.",
            "requirements_changed": "Yêu cầu đầu vào của sản phẩm đã thay đổi. Vui lòng tạo lại đơn hàng.",
            "store_module_disabled": "Mô-đun cửa hàng hiện đang tắt cho bot này.",
            "bot_inactive": "Bot hiện đang tạm ngưng.",
            "invalid_quantity": "Số lượng không hợp lệ.",
            "bank_topup_disabled": "Cửa hàng chưa bật hoặc chưa cấu hình nạp tiền ngân hàng.",
            "invalid_amount": "Số tiền nạp không hợp lệ.",
            "default": "Không thể xử lý đơn hàng lúc này. Vui lòng thử lại sau.",
        },
    },
    "en": {
        "retired_quantity_buttons": "Tap Buy now or select the product again to enter your details.",
        "product": "Product",
        "quantity": "Quantity",
        "total": "Total",
        "subtotal": "Subtotal",
        "current_balance": "Current wallet balance",
        "choose_payment": "Please choose a payment method:",
        "confirm_free_order": "Free order — tap Confirm to complete:",
        "confirm_btn": "✅ Confirm purchase",
        "confirm_free_btn": "✅ Confirm",
        "pay_wallet_btn": "💰 Pay with wallet",
        "pay_now_btn": "💵 Pay now",
        "pay_now_note": (
            "✅ Once your transfer matches the exact amount and memo, the system will "
            "automatically pay and process your order."
        ),
        "invalid_quantity_range": (
            "Invalid quantity. Please enter an integer from {min_qty} to {max_qty} "
            "(or send /cancel to stop)."
        ),
        "cancel_btn": "❌ Cancel",
        "cancelled": "Checkout cancelled.",
        "confirm_title": "📊 Order Confirmation",
        "inputs_label": "Order details",
        "order_created": "✅ Order Placed",
        "order_code": "Order code",
        "balance_after": "Remaining balance",
        "delivery_auto": (
            "⚡ Your order is being processed and will be delivered automatically shortly. "
            "You can check it in Purchase History."
        ),
        "delivery_manual": (
            "🕒 Your order is awaiting manual delivery by our team. "
            "You will be notified as soon as it is ready."
        ),
        "delivery_completed": "✅ Your order is complete!",
        "replayed_note": "(This order was already confirmed.)",
        "prompt_help": "Reply to this message or send /cancel to stop.",
        "field_prompts": {
            "email": "Enter the recipient email address.",
            "phone": "Enter your contact phone number.",
            "target": "Enter the target account/identifier.",
            "account_list": "Enter exactly {qty} unique account(s), one per line.",
            "slot_months": "Select subscription duration:",
        },
        "errors": {
            "insufficient_balance": "Insufficient VND wallet balance for this order.",
            "out_of_stock": "This product is out of stock for the requested quantity.",
            "insufficient_inventory": "Not enough inventory available for the requested quantity.",
            "price_changed": "Product price has changed. Please start checkout again.",
            "session_expired": "Checkout session expired. Please select the product again.",
            "quote_expired": "Quote expired. Please select the product again.",
            "session_not_draft": "This checkout session is no longer active.",
            "session_conflict": "Quote is outdated. Please reopen the product.",
            "session_not_found": "Checkout session not found.",
            "product_unconfigured": "This product is not configured for delivery yet.",
            "product_not_found": "This product is no longer available.",
            "supplier_unavailable": "Supplier source is currently unavailable.",
            "supplier_purchase_unsupported": "Automated purchase is not supported for this supplier.",
            "unsupported_purchase_requirements": "This product has unsupported input requirements.",
            "invalid_requirement_answer": "Invalid input. Please check and try again.",
            "source_changed": "Product fulfillment source changed. Please start checkout again.",
            "requirements_changed": "Product requirements changed. Please start checkout again.",
            "store_module_disabled": "The store module is currently disabled for this bot.",
            "bot_inactive": "This bot is currently inactive.",
            "invalid_quantity": "Invalid quantity.",
            "bank_topup_disabled": "Bank transfer top-ups are not configured or enabled.",
            "invalid_amount": "Invalid transfer amount.",
            "default": "Could not process checkout right now. Please try again later.",
        },
    },
}

ORDERS_TEXT = {
    "vi": {
        "title": "🗂 Lịch sử mua hàng",
        "empty": "Bạn chưa có đơn hàng nào.",
        "not_found": "Không tìm thấy đơn hàng.",
        "back_orders": "⬅️ Lịch sử mua",
        "order_code": "Mã đơn",
        "product": "Sản phẩm",
        "quantity": "Số lượng",
        "total": "Tổng tiền",
        "status": "Trạng thái",
        "payment": "Thanh toán",
        "created_at": "Thời gian",
        "delivery": "Nội dung bàn giao",
        "pending_note": "Đơn hàng đang được xử lý.",
        "statuses": {
            "pending": "Đang chờ",
            "processing": "Đang xử lý",
            "completed": "Hoàn tất",
            "failed": "Thất bại",
            "refunded": "Đã hoàn tiền",
        },
    },
    "en": {
        "title": "🗂 Purchase History",
        "empty": "You have no orders yet.",
        "not_found": "Order not found.",
        "back_orders": "⬅️ Purchase History",
        "order_code": "Order code",
        "product": "Product",
        "quantity": "Quantity",
        "total": "Total",
        "status": "Status",
        "payment": "Payment",
        "created_at": "Created",
        "delivery": "Delivered content",
        "pending_note": "Order is being processed.",
        "statuses": {
            "pending": "Pending",
            "processing": "Processing",
            "completed": "Completed",
            "failed": "Failed",
            "refunded": "Refunded",
        },
    },
}
