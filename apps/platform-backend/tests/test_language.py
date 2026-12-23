from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
)
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.localization import language_prompt, main_menu_text
from resellerbot_studio.db.catalog import CatalogRepository

TEST_CONTEXT = BotContext(
    bot_id=1,
    name="Apex Store",
    shop_name="Apex Digital",
    tagline="Digital Tools • Instant Delivery",
    channel_link="https://t.me/apex_store_news",
    telegram_support="@apex_support_one, @apex_support_two",
)


class MemoryUsers:
    def __init__(self, language: str | None = None) -> None:
        self.language = language

    async def get_language(self, telegram_user_id: int) -> str | None:
        return self.language

    async def set_language(self, telegram_user_id: int, language: str) -> None:
        self.language = language


class LanguageHandlerTests(IsolatedAsyncioTestCase):
    async def test_new_user_sees_language_picker(self) -> None:
        requests = await self.dispatch("/start")

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertEqual(send.text, language_prompt(TEST_CONTEXT))
        self.assertIn("⚡ Apex Digital", send.text)
        self.assertIn("Digital Tools • Instant Delivery", send.text)
        self.assertIn("📣 Channel: @apex_store_news", send.text)
        self.assertIn(
            "👑 Support: @apex_support_one • @apex_support_two",
            send.text,
        )
        self.assertEqual(
            [button.text for row in send.reply_markup.inline_keyboard for button in row],
            ["🇻🇳 Tiếng Việt", "🇬🇧 English"],
        )
        self.assertTrue(
            all(
                button.icon_custom_emoji_id is None
                for button in send.reply_markup.inline_keyboard[0]
            )
        )
        self.assertFalse(send.entities)

    async def test_returning_user_sees_saved_language_menu(self) -> None:
        requests = await self.dispatch("/menu", users=MemoryUsers("en"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertEqual(
            send.text, f"{main_menu_text('en', TEST_CONTEXT)}\n\n📌 Please choose an option:"
        )
        self.assertIn("Digital Tools • Instant Delivery", send.text)
        buttons = [button for row in send.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.text for button in buttons],
            [
                "🛒 Shop",
                "👤 Profile",
                "💰 Wallet",
                "🗂 Purchase History",
                "🎫 Warranty",
                "💬 Support",
                "🔗 API Access",
                "🌍 Language",
                "📣 Our Channel",
            ],
        )
        self.assertTrue(all(button.icon_custom_emoji_id is None for button in buttons))
        self.assertEqual(buttons[-1].url, "https://t.me/apex_store_news")

    async def test_menu_opens_inline_keyboard_without_an_extra_message(self) -> None:
        [message] = await self.dispatch("/menu", users=MemoryUsers("vi"))
        self.assertEqual(
            message.text, f"{main_menu_text('vi', TEST_CONTEXT)}\n\n📌 Vui lòng chọn menu:"
        )
        self.assertIsInstance(message.reply_markup, InlineKeyboardMarkup)

    async def test_menu_prompts_for_language_if_missing(self) -> None:
        [message] = await self.dispatch("/menu")
        self.assertEqual(message.text, language_prompt(TEST_CONTEXT))
        self.assertIsInstance(message.reply_markup, InlineKeyboardMarkup)

    async def test_menu_embeds_emoji_in_each_button_label(self) -> None:
        requests = await self.dispatch("/menu", users=MemoryUsers("vi"))
        send = requests[0]

        buttons = [button for row in send.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.text for button in buttons],
            [
                "🛒 Mua hàng",
                "👤 Hồ sơ",
                "💰 Ví",
                "🗂 Lịch sử mua",
                "🎫 Bảo hành",
                "💬 Hỗ trợ",
                "🔗 Liên kết API",
                "🌍 Ngôn ngữ",
                "📣 Kênh Telegram",
            ],
        )
        self.assertFalse(send.entities)
        self.assertTrue(all(button.icon_custom_emoji_id is None for button in buttons))

    async def test_start_displays_quick_keyboard_on_welcome_message(self) -> None:
        for language, rows in (
            ("vi", [["🛒 Sản phẩm", "💬 Hỗ trợ"], ["💰 Ví", "🔗 API"], ["🎫 Bảo hành"]]),
            ("en", [["🛒 Products", "💬 Support"], ["💰 Wallet", "🔗 API"], ["🎫 Warranty"]]),
        ):
            with self.subTest(language=language):
                [message] = await self.dispatch("/start", users=MemoryUsers(language))
                self.assertEqual(message.text, main_menu_text(language, TEST_CONTEXT))
                quick_menu = message.reply_markup
                self.assertIsInstance(quick_menu, ReplyKeyboardMarkup)
                self.assertTrue(quick_menu.is_persistent)
                self.assertEqual(
                    [[button.text for button in row] for row in quick_menu.keyboard], rows
                )

    async def test_quick_buttons_and_commands_open_the_inline_menu_pages(self) -> None:
        for command, vi_label, en_label, destination in (
            ("/products", "🛒 Sản phẩm", "🛒 Products", "shop"),
            ("/wallet", "💰 Ví", "💰 Wallet", "wallet"),
            ("/support", "💬 Hỗ trợ", "💬 Support", "support"),
            ("/api", "🔗 API", "🔗 API", "api"),
            ("/warranty", "🎫 Bảo hành", "🎫 Warranty", "warranty"),
        ):
            for language, label in (("vi", vi_label), ("en", en_label)):
                with self.subTest(command=command, language=language):
                    users = MemoryUsers(language)
                    _, inline = await self.dispatch(f"menu:{destination}", users=users)
                    for shortcut in (command, label):
                        messages = await self.dispatch(shortcut, users=users)
                        self.assertEqual(len(messages), 1, shortcut)
                        self.assertEqual(messages[0].text, inline.text)
                        self.assertEqual(messages[0].reply_markup, inline.reply_markup)

    async def test_products_command_prompts_for_language_if_missing(self) -> None:
        requests = await self.dispatch("/products")
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].text, language_prompt(TEST_CONTEXT))

    async def test_menu_explains_shop_in_vietnamese(self) -> None:
        requests = await self.dispatch("/start", users=MemoryUsers("vi"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertIn("Digital Tools • Instant Delivery", send.text)

    async def test_language_command_shows_picker(self) -> None:
        requests = await self.dispatch("/language", users=MemoryUsers("vi"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertEqual(send.text, language_prompt(TEST_CONTEXT))

    async def test_selecting_language_saves_choice_and_sends_one_welcome(self) -> None:
        for language, previous, first_button in (
            ("vi", None, "🛒 Sản phẩm"),
            ("en", "vi", "🛒 Products"),
        ):
            with self.subTest(language=language, previous=previous):
                users = MemoryUsers(previous)
                requests = await self.dispatch(f"language:{language}", users=users)

                self.assertEqual(users.language, language)
                self.assertTrue(any(isinstance(item, AnswerCallbackQuery) for item in requests))
                [edit] = [item for item in requests if isinstance(item, EditMessageReplyMarkup)]
                self.assertIsNone(edit.reply_markup)
                [welcome] = [item for item in requests if isinstance(item, SendMessage)]
                self.assertEqual(welcome.text, main_menu_text(language, TEST_CONTEXT))
                self.assertIsInstance(welcome.reply_markup, ReplyKeyboardMarkup)
                self.assertEqual(welcome.reply_markup.keyboard[0][0].text, first_button)

    async def test_support_links_to_admins_and_back_returns_to_menu(self) -> None:
        users = MemoryUsers("vi")
        requests = await self.dispatch("menu:support", users=users)

        self.assertTrue(any(isinstance(request, AnswerCallbackQuery) for request in requests))
        edit = next(request for request in requests if isinstance(request, EditMessageText))
        buttons = [button for row in edit.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.url for button in buttons[:2]],
            ["https://t.me/apex_support_one", "https://t.me/apex_support_two"],
        )
        self.assertEqual(buttons[-1].text, "⬅️ Quay lại")

        requests = await self.dispatch(buttons[-1].callback_data, users=users)
        edit = next(request for request in requests if isinstance(request, EditMessageText))
        self.assertEqual(
            edit.text, f"{main_menu_text('vi', TEST_CONTEXT)}\n\n📌 Vui lòng chọn menu:"
        )

    async def test_empty_shop_sends_categories_in_a_new_message(self) -> None:
        requests = await self.dispatch("menu:shop", users=MemoryUsers("en"))
        answer, send = requests
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertIsInstance(send, SendMessage)
        self.assertIn("No product categories are available yet.", send.text)
        self.assertEqual(
            [button.text for row in send.reply_markup.inline_keyboard for button in row],
            ["🔄 Refresh products"],
        )

    async def test_wallet_orders_and_api_show_their_english_status(self) -> None:
        for destination, expected in (
            ("wallet", "Wallet is coming soon."),
            ("orders", "You have no orders yet."),
            ("api", "API access is coming soon."),
        ):
            with self.subTest(destination=destination):
                requests = await self.dispatch(f"menu:{destination}", users=MemoryUsers("en"))
                edit = next(request for request in requests if isinstance(request, EditMessageText))
                self.assertIn(expected, edit.text)
                self.assertEqual(
                    edit.reply_markup.inline_keyboard[-1][0].callback_data, "menu:home"
                )

    async def test_menu_language_opens_picker_with_back_button(self) -> None:
        requests = await self.dispatch("menu:language", users=MemoryUsers("en"))

        edit = next(request for request in requests if isinstance(request, EditMessageText))
        self.assertEqual(edit.text, "🌍 Choose your language")
        buttons = [button for row in edit.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.text for button in buttons], ["🇻🇳 Tiếng Việt", "🇬🇧 English", "⬅️ Back"]
        )
        self.assertFalse(edit.entities)
        self.assertTrue(all(button.icon_custom_emoji_id is None for button in buttons))

    async def test_profile_displays_current_telegram_user_and_language(self) -> None:
        requests = await self.dispatch("menu:profile", users=MemoryUsers("en"))
        edit = next(request for request in requests if isinstance(request, EditMessageText))

        self.assertIn("Telegram: @test_customer", edit.text)
        self.assertIn("Language: English", edit.text)

    async def test_warranty_opens_the_support_contacts(self) -> None:
        requests = await self.dispatch("menu:warranty", users=MemoryUsers("vi"))
        edit = next(request for request in requests if isinstance(request, EditMessageText))

        self.assertIn("Bảo hành", edit.text)
        self.assertEqual(
            edit.reply_markup.inline_keyboard[0][0].url, "https://t.me/apex_support_one"
        )

    async def test_unknown_menu_button_is_acknowledged(self) -> None:
        requests = await self.dispatch("menu:unknown", users=MemoryUsers("en"))

        self.assertEqual(len(requests), 1)
        self.assertIsInstance(requests[0], AnswerCallbackQuery)
        self.assertTrue(requests[0].show_alert)

    async def test_invalid_language_callback_does_not_save(self) -> None:
        users = MemoryUsers()
        requests = await self.dispatch("language:fr", users=users)

        self.assertIsNone(users.language)
        answer = next(request for request in requests if isinstance(request, AnswerCallbackQuery))
        self.assertEqual(answer.text, "That language isn't available.")
        self.assertIsNotNone(answer.show_alert)

    async def test_non_private_start_is_ignored(self) -> None:
        requests = await self.dispatch("/start", chat_type="group")

        self.assertEqual(requests, [])

    async def dispatch(
        self,
        text: str,
        *,
        users: MemoryUsers | None = None,
        chat_type: str = "private",
    ) -> list[object]:
        requests: list[object] = []
        catalog = AsyncMock(spec=CatalogRepository)
        catalog.list_categories.return_value = []
        dispatcher = create_dispatcher(users or MemoryUsers(), catalog, bot_context=TEST_CONTEXT)

        if text.startswith(("language:", "menu:")):
            update = {
                "update_id": 1,
                "callback_query": {
                    "id": "callback-1",
                    "from": {
                        "id": 42,
                        "is_bot": False,
                        "first_name": "Test",
                        "username": "test_customer",
                    },
                    "chat_instance": "test-chat",
                    "data": text,
                    "message": {
                        "message_id": 2,
                        "date": 1760000000,
                        "chat": {"id": 42 if chat_type == "private" else -42, "type": chat_type},
                        "from": {"id": 9143028862, "is_bot": True, "first_name": "Bot"},
                        "text": language_prompt(TEST_CONTEXT),
                    },
                },
            }
        else:
            update = {
                "update_id": 1,
                "message": {
                    "message_id": 1,
                    "date": 1760000000,
                    "chat": {"id": 42 if chat_type == "private" else -42, "type": chat_type},
                    "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                    "text": text,
                    "entities": [
                        {"offset": 0, "length": len(text.split()[0]), "type": "bot_command"}
                    ]
                    if text.startswith("/")
                    else [],
                },
            }

        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as request:
                request.side_effect = lambda method, **kwargs: requests.append(method)
                await dispatcher.feed_raw_update(bot, update)
        return requests
