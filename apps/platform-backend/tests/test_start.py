from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import ReplyKeyboardMarkup

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.localization import main_menu_text
from resellerbot_studio.db.catalog import CatalogRepository

TEST_CONTEXT = BotContext(shop_name="Alpha Store", tagline="Instant digital delivery")


class MemoryUsers:
    async def get_language(self, telegram_user_id: int) -> str | None:
        return "vi"

    async def set_language(self, telegram_user_id: int, language: str) -> None:
        raise AssertionError("/start should not change the saved language")


class StartTests(IsolatedAsyncioTestCase):
    async def test_start_replies_in_private_chat(self) -> None:
        request = await self.dispatch_start(chat_type="private")

        request.assert_awaited_once()
        method = request.await_args.args[0]
        self.assertIsInstance(method, SendMessage)
        self.assertEqual(method.chat_id, 42)
        self.assertEqual(method.text, main_menu_text("vi", TEST_CONTEXT))
        self.assertIsInstance(method.reply_markup, ReplyKeyboardMarkup)

    async def test_start_does_not_reply_in_group(self) -> None:
        request = await self.dispatch_start(chat_type="group")

        request.assert_not_awaited()

    async def dispatch_start(self, chat_type: str) -> AsyncMock:
        update = {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": 1760000000,
                "chat": {"id": 42 if chat_type == "private" else -42, "type": chat_type},
                "from": {"id": 42, "is_bot": False, "first_name": "Test"},
                "text": "/start",
                "entities": [{"offset": 0, "length": 6, "type": "bot_command"}],
            },
        }
        dispatcher = create_dispatcher(
            MemoryUsers(), AsyncMock(spec=CatalogRepository), bot_context=TEST_CONTEXT
        )
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as request:
                await dispatcher.feed_raw_update(bot, update)
                return request
