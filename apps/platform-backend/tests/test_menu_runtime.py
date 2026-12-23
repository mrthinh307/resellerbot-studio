from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from aiogram.types import ReplyKeyboardRemove
from db_helpers import prepare_test_database
from sqlalchemy.ext.asyncio import async_sessionmaker
from test_bot_dynamic_content import VALID_PNG_DATA_URL, _callback_update, _message_update

from resellerbot_studio.bot.context import DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, BotMenu, BotSetting, CatalogCategory
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.menu.templates import menu_template


def button(identifier, action, **options):
    return {
        "id": identifier,
        "label": {"vi": f"VI {identifier}", "en": f"EN {identifier}"},
        "visible": True,
        "action": {"type": action, **options},
    }


class PublishedMenuTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        url = await prepare_test_database(self)
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.status = "active"
            bot.enabled_modules = ["store"]
            bot.owner_telegram_id = 42
        self.users = UserRepository(self.sessions, bot_id=1)
        self.dispatcher = create_dispatcher(
            context_loader=DatabaseBotContextLoader(self.sessions), session_factory=self.sessions
        )
        self.telegram = await self.enterAsyncContext(Bot("123:test"))
        self.config = menu_template("blank").model_dump(mode="json")
        self.config["welcome"].update(
            mode="custom", en="Hello {first_name}", vi="Chào {first_name}"
        )

    async def publish(self, version=1):
        async with self.sessions.begin() as session:
            menu = await session.get(BotMenu, 1)
            menu.published_config = self.config
            menu.published_version = version

    async def dispatch(self, text):
        requests = []
        update = _callback_update(text) if ":" in text else _message_update(text)
        with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
            telegram.side_effect = lambda method, **kwargs: requests.append(method)
            await self.dispatcher.feed_raw_update(self.telegram, update)
        return requests

    async def test_blank_menu_removes_keyboard_and_reserves_core_commands(self):
        await self.publish()
        async with self.sessions.begin() as session:
            setting = await session.get(BotSetting, 1)
            if setting is None:
                setting = BotSetting(bot_id=1)
                session.add(setting)
            setting.banner_data_url = VALID_PNG_DATA_URL
        [picker] = await self.dispatch("/start")
        self.assertEqual(picker.reply_markup.inline_keyboard[0][0].callback_data, "language:vi")
        for entry in ("language:en", "/start", "/menu"):
            requests = await self.dispatch(entry)
            [welcome] = [m for m in requests if isinstance(m, (SendPhoto, SendMessage))]
            self.assertIsInstance(welcome, SendPhoto)
            self.assertEqual(welcome.caption, "Hello Customer")
            self.assertIsInstance(welcome.reply_markup, ReplyKeyboardRemove)
        for text in ("/products", "/wallet", "/support", "/api", "/warranty"):
            [reply] = await self.dispatch(text)
            self.assertIn("not enabled", reply.text)
            self.assertIsNone(reply.reply_markup)
        self.assertEqual(await self.dispatch("🛒 Products"), [])
        for text in ("menu:shop", "menu:profile", "catalog:c:0:0:0"):
            [alert] = await self.dispatch(text)
            self.assertTrue(alert.show_alert)
        self.assertTrue(await self.dispatch("/admin"))
        self.assertTrue(await self.dispatch("/language"))
        await self.dispatch("language:vi")
        [reply] = await self.dispatch("/products")
        self.assertIn("chưa được bật", reply.text)

    async def test_quick_menu_refreshes_stale_labels_and_uses_current_language(self):
        await self.users.set_language(42, "en")
        info = button("info", "core.message", content={"vi": "Chào", "en": "<b>Text</b>"})
        link = button("link", "core.url", url="https://example.org")
        self.config["quick_menu"].update(enabled=True, rows=[[info, link]])
        await self.publish()
        [welcome] = await self.dispatch("/start")
        self.assertEqual([b.text for b in welcome.reply_markup.keyboard[0]], ["EN info", "EN link"])
        self.assertEqual(await self.users.get_menu_version(42), 1)
        self.assertEqual(await self.dispatch("VI info"), [])
        [message] = await self.dispatch("EN info")
        self.assertEqual(message.text, "<b>Text</b>")
        self.assertIsNone(message.parse_mode)
        [url] = await self.dispatch("EN link")
        self.assertEqual(url.reply_markup.inline_keyboard[0][0].url, "https://example.org")
        info["action"] = {"type": "core.profile"}
        await self.publish(2)
        [refresh] = await self.dispatch("EN info")
        self.assertEqual(refresh.text, "Hello Customer")
        self.assertEqual(await self.users.get_menu_version(42), 2)
        [profile] = await self.dispatch("EN info")
        self.assertIn("Profile", profile.text)
        info["visible"] = False
        await self.publish(3)
        [refresh] = await self.dispatch("EN info")
        self.assertEqual([b.text for b in refresh.reply_markup.keyboard[0]], ["EN link"])
        self.assertEqual(await self.dispatch("EN info"), [])
        *_, welcome = await self.dispatch("language:vi")
        self.assertEqual(welcome.reply_markup.keyboard[0][0].text, "VI link")

    async def test_menu_callbacks_and_commands_resolve_only_published_actions(self):
        await self.users.set_language(42, "en")
        await self.publish()
        profile = button("me", "core.profile")
        link = button("site", "core.url", url="https://example.org")
        self.config["inline_menu"].update(
            enabled=True, rows=[[profile, link]], show_after_welcome=False
        )
        async with self.sessions.begin() as session:
            menu = await session.get(BotMenu, 1)
            menu.draft_config = self.config
        [welcome] = await self.dispatch("/menu")
        self.assertEqual(welcome.text, "Hello Customer")
        await self.publish(2)
        [welcome] = await self.dispatch("/start")
        [inline] = await self.dispatch("/menu")
        me, url = inline.reply_markup.inline_keyboard[0]
        self.assertEqual(me.callback_data, "mb:2:me")
        self.assertEqual(url.url, "https://example.org")
        self.assertIsNone(url.callback_data)
        for data in ("mb:1:me", "mb:2:fake", "mb:2:site", "menu:profile"):
            [alert] = await self.dispatch(data)
            self.assertIsInstance(alert, AnswerCallbackQuery)
            self.assertTrue(alert.show_alert)
            self.assertIn("/start", alert.text)
        _, page = await self.dispatch(me.callback_data)
        self.assertIsInstance(page, EditMessageText)
        self.assertIn("@cust", page.text)
        _, back = await self.dispatch("menu:home")
        self.assertEqual(back.reply_markup, inline.reply_markup)
        self.config["inline_menu"]["show_after_welcome"] = True
        self.config["commands"] = menu_template("full_store").model_dump(mode="json")["commands"]
        await self.publish(3)
        _, menu = await self.dispatch("/start")
        self.assertEqual(menu.reply_markup.inline_keyboard[0][0].callback_data, "mb:3:me")
        [catalog] = await self.dispatch("/products")
        self.assertIn("Product categories", catalog.text)
        self.config["inline_menu"]["rows"].append(
            [button("api", "store.api"), button("help", "store.warranty")]
        )
        await self.publish(4)
        async with self.sessions.begin() as session:
            setting = await session.get(BotSetting, 1)
            setting.show_api_key_button = False
        [inline] = await self.dispatch("/menu")
        [warranty] = inline.reply_markup.inline_keyboard[1]
        self.assertEqual(warranty.callback_data, "mb:4:help")
        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.enabled_modules = []
        [inline] = await self.dispatch("/menu")
        self.assertEqual(len(inline.reply_markup.inline_keyboard), 1)
        [alert] = await self.dispatch("mb:4:help")
        self.assertTrue(alert.show_alert)
        [reply] = await self.dispatch("/products")
        self.assertIn("disabled", reply.text)

    async def test_category_actions_filter_hidden_foreign_and_removed_categories(self):
        await self.users.set_language(42, "en")
        async with self.sessions.begin() as session:
            other = BotInstance(tenant_id=1, name="Other", slug="other", enabled_modules=["store"])
            session.add(other)
            await session.flush()
            for ident, bot_id, visible in [(1, 1, True), (2, 1, False), (3, other.id, True)]:
                session.add(
                    CatalogCategory(
                        id=ident, bot_id=bot_id, name_vi="Mục", name_en="Items", is_visible=visible
                    )
                )
        row = [button(f"cat{i}", "store.category", category_id=i) for i in (1, 2, 3)]
        self.config["inline_menu"].update(enabled=True, rows=[row])
        await self.publish()
        [inline] = await self.dispatch("/menu")
        [visible] = inline.reply_markup.inline_keyboard[0]
        self.assertEqual(visible.callback_data, "mb:1:cat1")
        _, products = await self.dispatch(visible.callback_data)
        self.assertIn("Items", products.text)
        async with self.sessions.begin() as session:
            await session.delete(await session.get(CatalogCategory, 1))
        for data in ("mb:1:cat1", "mb:1:cat2", "mb:1:cat3"):
            [alert] = await self.dispatch(data)
            self.assertTrue(alert.show_alert)
        [welcome] = await self.dispatch("/menu")
        self.assertEqual(welcome.text, "Hello Customer")
