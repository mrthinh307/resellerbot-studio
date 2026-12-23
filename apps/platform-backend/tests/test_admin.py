import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import ForceReply, Message
from alembic import command
from alembic.config import Config
from db_helpers import prepare_test_database
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import config
from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import CatalogCategory, CatalogProduct
from resellerbot_studio.user_language import LanguagePreferences

OWNER = 2**40
CUSTOMER = 7


class OwnerConfigurationTests(TestCase):
    def test_owner_setting_accepts_only_numeric_user_id(self) -> None:
        with patch.object(config, "load_environment"):
            for value, expected in (("", None), (str(OWNER), OWNER)):
                with patch.dict("os.environ", OWNER_TELEGRAM_ID=value):
                    self.assertEqual(config.load_owner_telegram_id(), expected)
            for value in ("0", "@admin", "1_000", str(2**63)):
                with patch.dict("os.environ", OWNER_TELEGRAM_ID=value):
                    with self.assertRaisesRegex(SystemExit, "OWNER_TELEGRAM_ID"):
                        config.load_owner_telegram_id()


class AdminFlowTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        url = await prepare_test_database(self, "admin.db")
        self.engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(self.engine)
        self.sessions = async_sessionmaker(self.engine)
        self.catalog = CatalogRepository(self.sessions)
        self.users = AsyncMock(spec=LanguagePreferences)
        self.users.get_language.return_value = "en"
        self.dispatcher = self.make_dispatcher(OWNER)
        self.bot = await self.enterAsyncContext(Bot("123:test"))
        self.telegram = self.enterContext(patch.object(Bot, "__call__", new_callable=AsyncMock))
        self.telegram.side_effect = self.telegram_response
        self.message_id = 100

    def make_dispatcher(self, owner: int | None, *, enabled_modules: tuple[str, ...] = ("store",)):
        return create_dispatcher(
            self.users,
            self.catalog,
            bot_context=BotContext(
                bot_id=1, owner_telegram_id=owner, enabled_modules=enabled_modules
            ),
        )

    async def test_owner_access_uses_numeric_id_and_private_chat(self) -> None:
        self.users.get_language.return_value = None
        menu = await self.send("/admin")
        self.assertIn("Categories", self.buttons(menu))
        self.assertEqual(await self.send("/admin", user=CUSTOMER), None)
        self.assertEqual(await self.send("/admin", chat_type="group"), None)
        data = self.buttons(menu)["Categories"]
        self.assertEqual(await self.press(data, user=CUSTOMER), None)
        self.assertEqual(await self.press(data, chat_type="group"), None)
        self.dispatcher = self.make_dispatcher(None)
        self.assertEqual(await self.send("/admin"), None)
        self.dispatcher = self.make_dispatcher(OWNER, enabled_modules=())
        self.assertEqual(await self.send("/admin"), None)
        self.users.get_language.return_value = "en"
        self.dispatcher = self.make_dispatcher(OWNER)
        self.assertIsInstance(await self.send("/products"), SendMessage)

    async def test_create_requires_current_prompt_and_confirm_saves_once(self) -> None:
        preview = await self.draft_category()
        confirm = self.buttons(preview)["Confirm"]
        self.assertEqual(await self.press(confirm, user=CUSTOMER), None)
        self.assertEqual(await self.category_count(), 0)
        await asyncio.gather(self.press(confirm), self.press(confirm))
        self.assertEqual(await self.category_count(), 1)
        self.assertEqual(await self.audit_actions(), [(OWNER, "create", "category", 1)])
        self.assertEqual(list(await self.catalog.list_categories(offset=0, limit=10)), [])

    async def test_cancel_discards_draft_and_invalid_replies_preserve_prompt(self) -> None:
        preview = await self.draft_category()
        await self.press(self.buttons(preview)["Cancel"])
        answer = await self.press(self.buttons(preview)["Confirm"])
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertTrue(answer.show_alert)
        self.assertEqual(await self.category_count(), 0)

    async def test_publish_hide_rename_and_order_feed_the_customer_catalog(self) -> None:
        async with self.sessions.begin() as session:
            session.add_all(
                [
                    CatalogCategory(bot_id=1, id=1, name_vi="Kho", name_en="Stock"),
                    CatalogCategory(
                        bot_id=1, id=2, name_vi="Mẫu", name_en="Templates", is_visible=True
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    CatalogProduct(
                        bot_id=1,
                        category_id=1,
                        name_vi="Mã",
                        name_en="Code",
                        price_vnd=10,
                        is_visible=True,
                    ),
                    CatalogProduct(
                        bot_id=1, category_id=1, name_vi="Ẩn", name_en="Hidden", price_vnd=10
                    ),
                ]
            )

        products = await self.send("/products", user=CUSTOMER)
        refresh = self.buttons(products)["🔄 Refresh products"]
        self.assertNotIn("Stock", self.buttons(products))
        listing = await self.category_menu()
        detail = await self.press(self.buttons(listing)["⚪ Stock"])
        await self.confirm_action(detail, "Publish")
        self.assertIn("Stock", self.buttons(await self.press(refresh, user=CUSTOMER)))

        detail = await self.open_category("🟢 Stock")
        await self.press(self.buttons(detail)["Edit names"])
        await self.send("Tài liệu", reply_to=self.message_id)
        preview = await self.send("Resources", reply_to=self.message_id)
        await self.press(self.buttons(preview)["Confirm"])

        detail = await self.open_category("🟢 Resources")
        await self.press(self.buttons(detail)["Change order"])
        await self.send("2147483648", reply_to=self.message_id)
        preview = await self.send("4", reply_to=self.message_id)
        await self.press(self.buttons(preview)["Confirm"])
        self.assertEqual(
            [item.name_en for item in await self.catalog.list_categories(offset=0, limit=10)],
            ["Templates", "Resources"],
        )

        detail = await self.open_category("🟢 Resources")
        preview = await self.press(self.buttons(detail)["Hide"])
        self.assertIn("products", preview.text)
        await self.press(self.buttons(preview)["Confirm"])
        self.assertIsNone(await self.catalog.get_product(1))
        self.assertNotIn("Resources", self.buttons(await self.press(refresh, user=CUSTOMER)))
        await self.confirm_action(await self.open_category("⚪ Resources"), "Publish")
        self.assertIsNotNone(await self.catalog.get_product(1))
        self.assertIsNone(await self.catalog.get_product(2))
        self.assertEqual(
            [row[1] for row in await self.audit_actions()],
            ["publish", "rename", "reorder", "hide", "publish"],
        )

    async def test_audit_failure_rolls_back_catalog_write_and_allows_retry(self) -> None:
        preview = await self.draft_category()
        confirm = self.buttons(preview)["Confirm"]
        async with self.sessions.begin() as session:
            dialect = session.get_bind().dialect.name
            if dialect == "postgresql":
                await session.execute(
                    text(
                        "CREATE FUNCTION block_audit_fn() RETURNS trigger AS $$ "
                        "BEGIN RAISE EXCEPTION 'audit unavailable'; END; "
                        "$$ LANGUAGE plpgsql"
                    )
                )
                await session.execute(
                    text(
                        "CREATE TRIGGER block_audit BEFORE INSERT ON catalog_admin_audit "
                        "FOR EACH ROW EXECUTE FUNCTION block_audit_fn()"
                    )
                )
            else:
                await session.execute(
                    text(
                        "CREATE TRIGGER block_audit BEFORE INSERT ON catalog_admin_audit "
                        "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"
                    )
                )
        answer = await self.press(confirm)
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertIn("could not be saved", answer.text)
        self.assertEqual(await self.category_count(), 0)
        self.assertEqual(await self.audit_actions(), [])
        async with self.sessions.begin() as session:
            dialect = session.get_bind().dialect.name
            if dialect == "postgresql":
                await session.execute(text("DROP TRIGGER block_audit ON catalog_admin_audit"))
                await session.execute(text("DROP FUNCTION block_audit_fn()"))
            else:
                await session.execute(text("DROP TRIGGER block_audit"))
        await self.press(confirm)
        self.assertEqual(await self.category_count(), 1)

    async def test_admin_category_pagination_uses_saved_language(self) -> None:
        async with self.sessions.begin() as session:
            session.add_all(
                CatalogCategory(bot_id=1, name_vi=f"Nhóm {n}", name_en=f"Group {n}")
                for n in range(1, 10)
            )
        self.users.get_language.return_value = "vi"
        menu = await self.send("/admin")
        first = await self.press(self.buttons(menu)["Danh mục"])
        self.assertIn("⚪ Nhóm 1", self.buttons(first))
        self.assertNotIn("⚪ Nhóm 9", self.buttons(first))
        second = await self.press(self.buttons(first)["Trang sau ▶"])
        self.assertIn("⚪ Nhóm 9", self.buttons(second))

    async def category_menu(self):
        menu = await self.send("/admin")
        return await self.press(self.buttons(menu)["Categories"])

    async def open_category(self, label: str):
        listing = await self.category_menu()
        return await self.press(self.buttons(listing)[label])

    async def confirm_action(self, detail, action: str):
        preview = await self.press(self.buttons(detail)[action])
        return await self.press(self.buttons(preview)["Confirm"])

    async def draft_category(self):
        listing = await self.category_menu()
        prompt = await self.press(self.buttons(listing)["Add category"])
        self.assertIsInstance(prompt.reply_markup, ForceReply)
        self.assertIsNone(await self.send("Wrong prompt", reply_to=self.message_id - 1))
        invalid = await self.send(" " * 3, reply_to=self.message_id)
        self.assertIsInstance(invalid.reply_markup, ForceReply)
        await self.send(" Thử nghiệm ", reply_to=self.message_id)
        return await self.send(" Sample ", reply_to=self.message_id)

    async def category_count(self) -> int:
        async with self.sessions() as session:
            return len((await session.scalars(select(CatalogCategory))).all())

    async def audit_actions(self) -> list[tuple]:
        async with self.sessions() as session:
            rows = await session.execute(
                text(
                    "SELECT actor_telegram_id, action, entity_type, entity_id "
                    "FROM catalog_admin_audit ORDER BY id"
                )
            )
            return [tuple(row) for row in rows]

    @staticmethod
    def buttons(method: SendMessage | EditMessageText) -> dict[str, str]:
        return {
            button.text: button.callback_data
            for row in method.reply_markup.inline_keyboard
            for button in row
        }

    def telegram_response(self, method, **kwargs):
        if isinstance(method, SendMessage):
            self.message_id += 1
            return Message.model_validate(
                self.message(method.chat_id, "private", method.text, self.message_id),
                context={"bot": self.bot},
            )
        return True

    @staticmethod
    def message(user: int, chat_type: str, body: str, message_id: int) -> dict:
        return {
            "message_id": message_id,
            "date": 1760000000,
            "text": body,
            "chat": {"id": user if chat_type == "private" else -100, "type": chat_type},
            "from": {"id": user, "is_bot": False, "first_name": "Operator"},
        }

    async def send(self, body: str, *, user=OWNER, chat_type="private", reply_to=None):
        message = self.message(user, chat_type, body, self.message_id + 1)
        if reply_to is not None:
            message["reply_to_message"] = self.message(user, chat_type, "Prompt", reply_to)
        return await self.dispatch({"message": message})

    async def press(self, data: str, *, user=OWNER, chat_type="private"):
        return await self.dispatch(
            {
                "callback_query": {
                    "id": "callback",
                    "from": {"id": user, "is_bot": False, "first_name": "User"},
                    "chat_instance": "test",
                    "data": data,
                    "message": self.message(user, chat_type, "Menu", self.message_id),
                }
            }
        )

    async def dispatch(self, payload: dict):
        first_call = self.telegram.await_count
        await self.dispatcher.feed_raw_update(self.bot, {"update_id": 1, **payload})
        calls = self.telegram.await_args_list[first_call:]
        return calls[-1].args[0] if calls else None


class AdminMigrationTests(IsolatedAsyncioTestCase):
    async def test_upgrade_preserves_existing_catalog_and_preferences(self) -> None:
        url = await prepare_test_database(self, "upgrade.db")
        async with database_engine(url) as engine:
            async with engine.begin() as connection:
                await connection.run_sync(self.upgrade_to_catalog)
                await connection.execute(
                    text(
                        "INSERT INTO user_preferences (telegram_user_id, language) VALUES (7, 'vi')"
                    )
                )
                await connection.execute(
                    text(
                        "INSERT INTO catalog_categories (id, name_vi, name_en, is_visible) "
                        "VALUES (1, 'Mẫu', 'Sample', TRUE)"
                    )
                )
                await connection.execute(
                    text(
                        "INSERT INTO catalog_products (category_id, name_vi, name_en, price_vnd) "
                        "VALUES (1, 'Mã', 'Code', 40000)"
                    )
                )
            await upgrade_database(engine)
            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT language FROM user_preferences")), "vi"
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT name_en FROM catalog_categories")),
                    "Sample",
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT price_vnd FROM catalog_products")), 40000
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT COUNT(*) FROM catalog_admin_audit")), 0
                )

    @staticmethod
    def upgrade_to_catalog(connection: Connection) -> None:
        alembic = Config(config.BACKEND_ROOT / "alembic.ini")
        alembic.attributes["connection"] = connection
        command.upgrade(alembic, "0002_catalog")
