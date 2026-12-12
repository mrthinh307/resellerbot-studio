from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from supermax_store.bot.dispatcher import create_dispatcher
from supermax_store.bot.localization import language_prompt, main_menu_text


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
        self.assertEqual(send.text, language_prompt())
        self.assertIn("🏎️ TU TU TU DU! MAX VERSTAPPEN! 🏁🦁", send.text)
        self.assertIn("🤖 Tài khoản AI • Công cụ MMO • Sản phẩm số", send.text)
        self.assertIn("🧰 AI Accounts • MMO Tools • Digital Products", send.text)
        self.assertIn("📢 Telegram Channel: @mmo_ai_free_today", send.text)
        self.assertIn(
            "👑 Admins: @josverstappen0203 • @maxverstappen3007",
            send.text,
        )
        self.assertEqual(
            [button.text for row in send.reply_markup.inline_keyboard for button in row],
            ["🇻🇳 Tiếng Việt", "🇬🇧 English"],
        )

    async def test_returning_user_sees_saved_language_menu(self) -> None:
        requests = await self.dispatch("/start", users=MemoryUsers("en"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertEqual(send.text, main_menu_text("en"))
        self.assertIn("AI Accounts • MMO Tools • Digital Products", send.text)
        buttons = [button for row in send.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.text for button in buttons],
            ["🛒 Shop", "💰 Wallet", "📦 My Orders", "💬 Support", "🌐 Language", "📢 Our Channel"],
        )
        self.assertEqual(buttons[-1].url, "https://t.me/mmo_ai_free_today")

    async def test_menu_explains_shop_in_vietnamese(self) -> None:
        requests = await self.dispatch("/start", users=MemoryUsers("vi"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertIn("Tài khoản AI • Công cụ MMO • Sản phẩm số", send.text)

    async def test_language_command_shows_picker(self) -> None:
        requests = await self.dispatch("/language", users=MemoryUsers("vi"))

        send = next(request for request in requests if isinstance(request, SendMessage))
        self.assertEqual(send.text, language_prompt())

    async def test_selecting_language_saves_choice_and_shows_menu(self) -> None:
        users = MemoryUsers()
        requests = await self.dispatch("language:vi", users=users)

        self.assertEqual(users.language, "vi")
        self.assertTrue(any(isinstance(request, AnswerCallbackQuery) for request in requests))
        edit = next(request for request in requests if isinstance(request, EditMessageText))
        self.assertEqual(edit.text, main_menu_text("vi"))
        self.assertEqual(edit.reply_markup.inline_keyboard[0][0].text, "🛒 Cửa hàng")

    async def test_support_links_to_admins_and_back_returns_to_menu(self) -> None:
        users = MemoryUsers("vi")
        requests = await self.dispatch("menu:support", users=users)

        self.assertTrue(any(isinstance(request, AnswerCallbackQuery) for request in requests))
        edit = next(request for request in requests if isinstance(request, EditMessageText))
        buttons = [button for row in edit.reply_markup.inline_keyboard for button in row]
        self.assertEqual(
            [button.url for button in buttons[:2]],
            ["https://t.me/josverstappen0203", "https://t.me/maxverstappen3007"],
        )
        self.assertEqual(buttons[-1].text, "⬅️ Quay lại")

        requests = await self.dispatch(buttons[-1].callback_data, users=users)
        edit = next(request for request in requests if isinstance(request, EditMessageText))
        self.assertEqual(edit.text, main_menu_text("vi"))

    async def test_shop_wallet_and_orders_show_their_english_status(self) -> None:
        for destination, expected in (
            ("shop", "The product catalog is coming soon."),
            ("wallet", "Wallet is coming soon."),
            ("orders", "You have no orders yet."),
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
        self.assertEqual(edit.text, "🌐 Choose your language")
        self.assertEqual(edit.reply_markup.inline_keyboard[-1][0].text, "⬅️ Back")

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
        dispatcher = create_dispatcher(users or MemoryUsers())

        if text.startswith(("language:", "menu:")):
            update = {
                "update_id": 1,
                "callback_query": {
                    "id": "callback-1",
                    "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                    "chat_instance": "test-chat",
                    "data": text,
                    "message": {
                        "message_id": 2,
                        "date": 1760000000,
                        "chat": {"id": 42 if chat_type == "private" else -42, "type": chat_type},
                        "from": {"id": 9143028862, "is_bot": True, "first_name": "Bot"},
                        "text": language_prompt(),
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
                    ],
                },
            }

        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as request:
                request.side_effect = lambda method, **kwargs: requests.append(method)
                await dispatcher.feed_raw_update(bot, update)
        return requests
