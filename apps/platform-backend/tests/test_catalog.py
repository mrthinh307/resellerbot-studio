from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import InlineKeyboardButton
from db_helpers import prepare_test_database
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.keyboards import CatalogAction, CatalogButton
from resellerbot_studio.bot.localization import STORE_DISABLED_TEXT
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import CatalogCategory, CatalogProduct
from resellerbot_studio.menu.schemas import CategoryColors
from resellerbot_studio.user_language import LanguagePreferences


class CatalogFlowTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        url = await prepare_test_database(self, "catalog.db")
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        self.users = AsyncMock(spec=LanguagePreferences)
        self.users.get_language.return_value = "vi"
        self.dispatcher = create_dispatcher(
            self.users,
            CatalogRepository(self.sessions),
            bot_context=BotContext(bot_id=1, enabled_modules=("store",)),
        )

        async with self.sessions.begin() as session:
            session.add_all(
                [
                    CatalogCategory(
                        bot_id=1, id=1, name_vi="Giấy phép", name_en="Licenses", is_visible=True
                    ),
                    CatalogCategory(
                        bot_id=1, id=2, name_vi="Tài nguyên", name_en="Resources", is_visible=True
                    ),
                    CatalogCategory(bot_id=1, id=3, name_vi="Danh mục ẩn", name_en="Hidden"),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    CatalogProduct(
                        bot_id=1,
                        id=1,
                        category_id=1,
                        name_vi="Mã dùng thử",
                        name_en="Trial license",
                        description_vi="Kích hoạt bằng mã.",
                        description_en="Activate with a code.",
                        price_vnd=125000,
                        is_visible=True,
                    ),
                    CatalogProduct(
                        bot_id=1,
                        id=2,
                        category_id=1,
                        name_vi="Sản phẩm ẩn",
                        name_en="Hidden product",
                        price_vnd=50000,
                    ),
                    CatalogProduct(
                        bot_id=1,
                        id=3,
                        category_id=3,
                        name_vi="Thuộc danh mục ẩn",
                        name_en="In hidden category",
                        price_vnd=55000,
                        is_visible=True,
                    ),
                ]
            )
            if session.get_bind().dialect.name == "postgresql":
                await session.flush()
                await session.execute(
                    text(
                        "SELECT setval(pg_get_serial_sequence('catalog_categories', 'id'), "
                        "COALESCE((SELECT MAX(id) FROM catalog_categories), 1))"
                    )
                )
                await session.execute(
                    text(
                        "SELECT setval(pg_get_serial_sequence('catalog_products', 'id'), "
                        "COALESCE((SELECT MAX(id) FROM catalog_products), 1))"
                    )
                )

    async def test_browses_from_category_to_detail_and_back(self) -> None:
        categories = await self.new_message("menu:shop")
        category_button = self.button(categories, "Giấy phép")
        self.assertEqual(category_button.style, "success")
        self.assertIsNone(self.button(categories, "Tài nguyên").style)
        self.assertNotIn("Danh mục ẩn", self.labels(categories))
        self.assertEqual(
            self.labels(categories), ["Giấy phép", "Tài nguyên", "🔄 Cập nhật sản phẩm"]
        )
        refreshed = await self.screen(self.button(categories, "🔄 Cập nhật sản phẩm").callback_data)
        self.assertEqual(refreshed.reply_markup, categories.reply_markup)

        products = await self.screen(category_button.callback_data)
        product_button = self.button(products, "Mã dùng thử | 125k")
        self.assertNotIn("Sản phẩm ẩn | 50k", self.labels(products))

        self.assertEqual(self.labels(products)[-2:], ["⬅️ Danh mục", "🔄 Cập nhật sản phẩm"])

        detail = await self.new_message(product_button.callback_data)
        self.assertIn("Giá: 125.000 VND", detail.text)
        self.assertIn("Kích hoạt bằng mã.", detail.text)
        self.assertIsNone(detail.reply_markup)
        back = await self.screen(self.button(products, "⬅️ Danh mục").callback_data)
        self.assertEqual(back.reply_markup, categories.reply_markup)

    async def test_category_colors_follow_visible_stock_and_bot_settings(self) -> None:
        async with self.sessions.begin() as session:
            product = await session.get(CatalogProduct, 1)
            product.stock_quantity = 0

        for enabled in (True, False):
            colors = CategoryColors(enabled=enabled, out_of_stock="primary", empty="danger")
            self.dispatcher = create_dispatcher(
                self.users,
                CatalogRepository(self.sessions),
                bot_context=BotContext(category_colors=colors),
            )
            screen = await self.new_message("menu:shop")
            self.assertEqual(self.button(screen, "Giấy phép").style, "primary" if enabled else None)
            self.assertEqual(self.button(screen, "Tài nguyên").style, "danger" if enabled else None)
            refresh = self.button(screen, "🔄 Cập nhật sản phẩm")
            self.assertIsNone(refresh.style)
            if enabled:
                async with self.sessions.begin() as session:
                    other = await session.get(CatalogProduct, 2)
                    other.is_visible = True
                    other.stock_quantity = 1
                updated = await self.screen(refresh.callback_data)
                self.assertEqual(self.button(updated, "Giấy phép").style, "success")

    async def test_refresh_rereads_english_catalog_and_empty_category(self) -> None:
        self.users.get_language.return_value = "en"
        categories = await self.new_message("menu:shop")
        empty = await self.screen(self.button(categories, "Resources").callback_data)
        self.assertIn("No products are available in this category yet.", empty.text)

        async with self.sessions.begin() as session:
            session.add(
                CatalogProduct(
                    bot_id=1,
                    category_id=2,
                    name_vi="Tài liệu mẫu",
                    name_en="Sample guide",
                    price_vnd=80000,
                    is_visible=True,
                )
            )
        refreshed = await self.screen(self.button(empty, "🔄 Refresh products").callback_data)
        self.assertIn("Sample guide | $3.20", self.labels(refreshed))

    async def test_next_page_and_back_keep_catalog_position(self) -> None:
        async with self.sessions.begin() as session:
            for identifier in range(4, 12):
                session.add(
                    CatalogCategory(
                        bot_id=1,
                        id=identifier,
                        name_vi=f"Nhóm {identifier}",
                        name_en=f"Group {identifier}",
                        is_visible=True,
                    )
                )
        first = await self.new_message("menu:shop")
        second = await self.screen(self.button(first, "Trang sau ▶").callback_data)
        self.assertNotIn("Giấy phép", self.labels(second))
        group = await self.screen(self.button(second, "Nhóm 11").callback_data)
        back = await self.screen(self.button(group, "⬅️ Danh mục").callback_data)
        self.assertEqual(back.reply_markup, second.reply_markup)

    async def test_categories_keyboard_uses_configured_columns_and_page_size(self) -> None:
        self.dispatcher = create_dispatcher(
            self.users,
            CatalogRepository(self.sessions),
            bot_context=BotContext(
                bot_id=1,
                enabled_modules=("store",),
                catalog_category_rows=2,
                catalog_category_columns=3,
            ),
        )
        async with self.sessions.begin() as session:
            for identifier in range(4, 9):
                session.add(
                    CatalogCategory(
                        bot_id=1,
                        id=identifier,
                        name_vi=f"Nhóm {identifier}",
                        name_en=f"Group {identifier}",
                        is_visible=True,
                    )
                )

        first = await self.new_message("menu:shop")
        keyboard = first.reply_markup.inline_keyboard
        self.assertEqual([len(row) for row in keyboard[:2]], [3, 3])
        self.assertEqual(
            self.labels(first)[:6],
            ["Giấy phép", "Tài nguyên", "Nhóm 4", "Nhóm 5", "Nhóm 6", "Nhóm 7"],
        )
        self.assertIn("Trang sau ▶", self.labels(first))

        second = await self.screen(self.button(first, "Trang sau ▶").callback_data)
        self.assertEqual(self.labels(second)[0], "Nhóm 8")
        self.assertNotIn("Trang sau ▶", self.labels(second))

    async def test_default_category_grid_stays_four_by_two(self) -> None:
        async with self.sessions.begin() as session:
            for identifier in range(4, 10):
                session.add(
                    CatalogCategory(
                        bot_id=1,
                        id=identifier,
                        name_vi=f"Nhóm {identifier}",
                        name_en=f"Group {identifier}",
                        is_visible=True,
                    )
                )

        exactly_full = await self.new_message("menu:shop")
        self.assertEqual(
            [len(row) for row in exactly_full.reply_markup.inline_keyboard[:4]], [2] * 4
        )
        self.assertNotIn("Trang sau ▶", self.labels(exactly_full))

        async with self.sessions.begin() as session:
            session.add(
                CatalogCategory(
                    bot_id=1,
                    id=10,
                    name_vi="Nhóm 10",
                    name_en="Group 10",
                    is_visible=True,
                )
            )
        overflow = await self.screen(
            self.button(exactly_full, "🔄 Cập nhật sản phẩm").callback_data
        )
        self.assertIn("Trang sau ▶", self.labels(overflow))

    async def test_stale_and_malformed_buttons_are_acknowledged_without_showing_hidden_data(
        self,
    ) -> None:
        for data in (
            CatalogButton(action=CatalogAction.PRODUCT, item_id=2).pack(),
            CatalogButton(action=CatalogAction.PRODUCT, item_id=3).pack(),
            CatalogButton(action=CatalogAction.PRODUCTS, item_id=3).pack(),
            "catalog:l:1:-1:0",
        ):
            with self.subTest(data=data):
                [answer] = await self.dispatch(data)
                self.assertIsInstance(answer, AnswerCallbackQuery)
                self.assertTrue(answer.show_alert)

    async def test_catalog_rejects_requests_when_store_module_disabled(self) -> None:
        self.dispatcher = create_dispatcher(
            self.users,
            CatalogRepository(self.sessions),
            bot_context=BotContext(bot_id=1, enabled_modules=()),
        )
        [answer] = await self.dispatch("menu:shop")
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertTrue(answer.show_alert)
        self.assertEqual(answer.text, STORE_DISABLED_TEXT["vi"])

    async def screen(self, data: str) -> EditMessageText:
        answer, edit = await self.dispatch(data)
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertIsInstance(edit, EditMessageText)
        self.assertEqual(edit.message_id, 1)
        return edit

    async def new_message(self, data: str) -> SendMessage:
        answer, message = await self.dispatch(data)
        self.assertIsInstance(answer, AnswerCallbackQuery)
        self.assertIsInstance(message, SendMessage)
        self.assertEqual(message.chat_id, 42)
        return message

    def labels(self, screen: EditMessageText | SendMessage) -> list[str]:
        return [button.text for row in screen.reply_markup.inline_keyboard for button in row]

    def button(self, screen: EditMessageText | SendMessage, name: str) -> InlineKeyboardButton:
        return next(
            button
            for row in screen.reply_markup.inline_keyboard
            for button in row
            if button.text == name
        )

    async def dispatch(self, data: str) -> list[object]:
        update = {
            "update_id": 1,
            "callback_query": {
                "id": "catalog-callback",
                "from": {"id": 42, "is_bot": False, "first_name": "Customer"},
                "chat_instance": "test-chat",
                "data": data,
                "message": {
                    "message_id": 1,
                    "date": 1760000000,
                    "chat": {"id": 42, "type": "private"},
                    "text": "Catalog",
                },
            },
        }
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                await self.dispatcher.feed_raw_update(bot, update)
                return [call.args[0] for call in telegram.await_args_list]
