from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

import httpx
from aiogram import Bot
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import InlineKeyboardButton
from alembic import command
from alembic.config import Config
from db_helpers import prepare_test_database
from e2e_app_factory import _e2e_token_verifier
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import __main__ as cli_main
from resellerbot_studio import config as app_config
from resellerbot_studio.admin_api.app import create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.runtime import BotRuntimeManager, MultiPollingRunner
from resellerbot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    ProductChange,
    ProductOperation,
)
from resellerbot_studio.db.bot_config import BotConfigRepository, SupplierSourceResultStatus
from resellerbot_studio.db.catalog import CatalogRepository, ProductSaveStatus
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BotInstance,
    BotSetting,
    CatalogAdminAudit,
    CatalogCategory,
    CatalogProduct,
    PlatformUser,
)
from resellerbot_studio.security import generate_encryption_key
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    SupplierRateLimitError,
)
from resellerbot_studio.suppliers.canboso import CanbosoV2Adapter
from resellerbot_studio.suppliers.grouping import (
    DIGITAL_AI_GROUPING_PRESET,
    CategoryGroupingConfig,
    CategoryGroupingRule,
    dump_grouping_config,
    match_grouping_rule,
    parse_grouping_config,
)
from resellerbot_studio.suppliers.internal_source import InternalSourceV1Adapter
from resellerbot_studio.suppliers.pricing import calculate_reseller_price_vnd
from resellerbot_studio.suppliers.registry import (
    candidate_providers_for_detection,
    detect_supplier_provider,
)
from resellerbot_studio.suppliers.sync import SupplierSyncService
from resellerbot_studio.user_language import LanguagePreferences

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
ADMIN_EMAIL = "superadmin@example.test"
ADMIN_PASSWORD = "super-admin-passphrase"
OWNER_B_EMAIL = "ownerb@example.test"
OWNER_B_PASSWORD = "owner-b-passphrase"
SECRET_API_KEY = "cb_live_super_secret_key_987654321"


class _FakeBot(Bot):
    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.sent_messages: list[SendMessage] = []

    async def __call__(self, method: Any, request_timeout: int | None = None) -> Any:
        if isinstance(method, SendMessage):
            self.sent_messages.append(method)
            return True
        return True


class _ControllableAdapter:
    def __init__(
        self,
        *,
        balance: SupplierBalance | None = None,
        products: list[ExternalSupplierProduct] | None = None,
        balance_error: Exception | None = None,
        products_error: Exception | None = None,
    ) -> None:
        self.balance = balance or SupplierBalance(
            balance_vnd=250_000, raw_balance=250_000.0, currency="VND"
        )
        self.products = products if products is not None else []
        self.balance_error = balance_error
        self.products_error = products_error
        self.calls: list[str] = []

    async def fetch_balance(self) -> SupplierBalance:
        self.calls.append("fetch_balance")
        if self.balance_error is not None:
            raise self.balance_error
        return self.balance

    async def test_connection(self) -> SupplierBalance:
        self.calls.append("test_connection")
        if self.balance_error is not None:
            raise self.balance_error
        return self.balance

    async def list_products(self) -> list[ExternalSupplierProduct]:
        self.calls.append("list_products")
        if self.products_error is not None:
            raise self.products_error
        return list(self.products)


class PricingAndConfigTests(TestCase):
    def test_calculate_reseller_price_vnd(self) -> None:
        self.assertEqual(calculate_reseller_price_vnd(0, 20), 1)
        self.assertEqual(calculate_reseller_price_vnd(-100, 20), 1)
        self.assertEqual(calculate_reseller_price_vnd(50_000, None), 60_000)
        self.assertEqual(calculate_reseller_price_vnd(50_000, -5), 60_000)
        self.assertEqual(calculate_reseller_price_vnd(100_000, 20), 120_000)
        self.assertEqual(calculate_reseller_price_vnd(12_300, 10), 14_000)
        self.assertEqual(calculate_reseller_price_vnd(10_400, 0), 10_000)
        self.assertEqual(calculate_reseller_price_vnd(400, 0), 400)

    def test_supplier_config_and_cli_parsing(self) -> None:
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(app_config, "load_environment"),
        ):
            self.assertEqual(app_config.load_supplier_sync_interval(), 300.0)
            self.assertEqual(app_config.load_usd_to_vnd_rate(), 25_000)

        with (
            patch.dict(
                "os.environ",
                {"SUPPLIER_SYNC_INTERVAL_SECONDS": "0", "USD_TO_VND_RATE": "26000"},
                clear=True,
            ),
            patch.object(app_config, "load_environment"),
        ):
            self.assertEqual(app_config.load_supplier_sync_interval(), 0.0)
            self.assertEqual(app_config.load_usd_to_vnd_rate(), 26_000)

        for bad_interval in ("29.9", "-1", "nan", "inf", "abc"):
            with (
                self.subTest(bad_interval=bad_interval),
                patch.dict(
                    "os.environ",
                    {"SUPPLIER_SYNC_INTERVAL_SECONDS": bad_interval},
                    clear=True,
                ),
                patch.object(app_config, "load_environment"),
                self.assertRaisesRegex(SystemExit, "SUPPLIER_SYNC_INTERVAL_SECONDS"),
            ):
                app_config.load_supplier_sync_interval()

        for bad_rate in ("0", "-10", "25.5", "abc"):
            with (
                self.subTest(bad_rate=bad_rate),
                patch.dict("os.environ", {"USD_TO_VND_RATE": bad_rate}, clear=True),
                patch.object(app_config, "load_environment"),
                self.assertRaisesRegex(SystemExit, "USD_TO_VND_RATE"),
            ):
                app_config.load_usd_to_vnd_rate()

        parsed = cli_main._parse_args(["--supplier-sync-interval", "0"])
        self.assertEqual(parsed.supplier_sync_interval, 0.0)
        parsed_valid = cli_main._parse_args(["--supplier-sync-interval", "45"])
        self.assertEqual(parsed_valid.supplier_sync_interval, 45.0)
        with self.assertRaises(SystemExit):
            cli_main._parse_args(["--supplier-sync-interval", "10"])


class Migration0007Tests(IsolatedAsyncioTestCase):
    async def test_migration_0007_upgrade_and_downgrade(self) -> None:
        url = await prepare_test_database(self, "migration_0007.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )

                def _inspect(sync_conn: Any):
                    inspector = inspect(sync_conn)
                    columns = {col["name"] for col in inspector.get_columns("catalog_products")}
                    indexes = {idx["name"] for idx in inspector.get_indexes("catalog_products")}
                    uniques = {
                        uq["name"] for uq in inspector.get_unique_constraints("catalog_products")
                    }
                    return columns, indexes, uniques

                columns, indexes, uniques = await connection.run_sync(_inspect)
                self.assertTrue(
                    {
                        "source_id",
                        "external_product_id",
                        "external_product_type",
                        "purchase_requirements",
                        "source_price_vnd",
                        "stock_quantity",
                        "pricing_mode",
                        "last_synced_at",
                    }.issubset(columns)
                )
                self.assertIn("ix_catalog_products_source_id", indexes)
                self.assertIn("uq_catalog_products_bot_source_external", uniques)

            def _downgrade_to_0006(sync_conn: Any) -> None:
                alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
                alembic.attributes["connection"] = sync_conn
                command.downgrade(alembic, "0006_supplier_sources")

            async with engine.begin() as connection:
                await connection.run_sync(_downgrade_to_0006)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0006_supplier_sources",
                )

                def _inspect_after(sync_conn: Any):
                    inspector = inspect(sync_conn)
                    columns = {col["name"] for col in inspector.get_columns("catalog_products")}
                    indexes = {idx["name"] for idx in inspector.get_indexes("catalog_products")}
                    return columns, indexes

                columns_after, indexes_after = await connection.run_sync(_inspect_after)
                self.assertNotIn("source_id", columns_after)
                self.assertNotIn("pricing_mode", columns_after)
                self.assertNotIn("ix_catalog_products_source_id", indexes_after)

            await upgrade_database(engine)


class Migration0009Tests(IsolatedAsyncioTestCase):
    async def test_migration_0009_upgrade_and_downgrade(self) -> None:
        url = await prepare_test_database(self, "migration_0009.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )
                columns = await connection.run_sync(
                    lambda sync_conn: {
                        col["name"] for col in inspect(sync_conn).get_columns("bot_settings")
                    }
                )
                self.assertIn("auto_sync_catalog", columns)
                self.assertTrue(
                    await connection.scalar(
                        text("SELECT auto_sync_catalog FROM bot_settings WHERE bot_id = 1")
                    )
                )

            def _downgrade_to_0008(sync_conn: Any) -> None:
                alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
                alembic.attributes["connection"] = sync_conn
                command.downgrade(alembic, "0008_bot_menu_builder")

            async with engine.begin() as connection:
                await connection.run_sync(_downgrade_to_0008)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0008_bot_menu_builder",
                )
                columns_after = await connection.run_sync(
                    lambda sync_conn: {
                        col["name"] for col in inspect(sync_conn).get_columns("bot_settings")
                    }
                )
                self.assertNotIn("auto_sync_catalog", columns_after)

            await upgrade_database(engine)
            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )


class CanbosoAdapterTests(IsolatedAsyncioTestCase):
    async def test_balance_products_and_url_normalization(self) -> None:
        requested_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested_urls.append(str(request.url))
            self.assertEqual(request.url.params.get("key"), SECRET_API_KEY)
            if request.url.path == "/api/v2/telegram-buyer/balance":
                return httpx.Response(
                    200,
                    json={"balance": 12.5, "currency": "USD", "updatedAt": "2026-12-14T00:00:00Z"},
                )
            if request.url.path == "/api/v2/telegram-buyer/products":
                return httpx.Response(
                    200,
                    json={
                        "products": [
                            {
                                "productId": "prod-usd",
                                "name": "  GPT Plus  ",
                                "description": "  Monthly  ",
                                "productType": "account",
                                "price": {"amount": 4, "currency": "USD"},
                                "availability": {"available": 7, "sold": 10},
                                "purchaseRequirements": {"fields": ["email"]},
                            },
                            {
                                "productId": "prod-vnd",
                                "name": "Canva Pro",
                                "price": {"amount": 45000, "currency": "VND"},
                                "availability": {"available": None, "sold": 3},
                            },
                            {"productId": "", "name": "Invalid", "price": {"amount": 1000}},
                            {"productId": "bad-price", "name": "Bad", "price": {"amount": 0}},
                        ]
                    },
                )
            return httpx.Response(404, json={"success": False})

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test/api/swagger/",
            SECRET_API_KEY,
            usd_to_vnd_rate=25_000,
            transport=httpx.MockTransport(handler),
        )
        balance = await adapter.test_connection()
        self.assertEqual(balance.balance_vnd, 312_500)
        self.assertEqual(balance.currency, "USD")

        products = await adapter.list_products()
        self.assertEqual(len(products), 2)
        self.assertEqual(products[0].external_id, "prod-usd")
        self.assertEqual(products[0].name, "GPT Plus")
        self.assertEqual(products[0].source_price_vnd, 100_000)
        self.assertEqual(products[0].stock_quantity, 7)
        self.assertEqual(products[0].sold_count, 10)
        self.assertEqual(products[0].purchase_requirements, {"fields": ["email"]})
        self.assertEqual(products[1].external_id, "prod-vnd")
        self.assertEqual(products[1].source_price_vnd, 45_000)
        self.assertIsNone(products[1].stock_quantity)
        self.assertTrue(
            requested_urls[0].startswith("https://supplier.example.test/api/v2/telegram-buyer/")
        )

    async def test_error_mapping_and_secret_redaction(self) -> None:
        async def run_with_response(response_or_exc: httpx.Response | Exception) -> Exception:
            def handler(request: httpx.Request) -> httpx.Response:
                if isinstance(response_or_exc, Exception):
                    raise response_or_exc
                return response_or_exc

            adapter = CanbosoV2Adapter(
                "https://supplier.example.test",
                SECRET_API_KEY,
                transport=httpx.MockTransport(handler),
            )
            with self.assertRaises(SupplierError) as ctx:
                await adapter.fetch_balance()
            self.assertNotIn(SECRET_API_KEY, str(ctx.exception))
            self.assertNotIn("key=", str(ctx.exception))
            return ctx.exception

        err_401 = await run_with_response(httpx.Response(401, json={"error": "bad"}))
        self.assertIsInstance(err_401, SupplierAuthError)

        err_429_hdr = await run_with_response(
            httpx.Response(429, headers={"Retry-After": "18"}, json={})
        )
        self.assertIsInstance(err_429_hdr, SupplierRateLimitError)
        self.assertEqual(err_429_hdr.retry_after, 18)

        err_429_body = await run_with_response(
            httpx.Response(429, json={"rateLimit": {"retryAfter": 9}})
        )
        self.assertIsInstance(err_429_body, SupplierRateLimitError)
        self.assertEqual(err_429_body.retry_after, 9)

        dummy_req = httpx.Request(
            "GET",
            f"https://supplier.example.test/api/v2/telegram-buyer/balance?key={SECRET_API_KEY}",
        )
        err_net = await run_with_response(httpx.ConnectError("boom", request=dummy_req))
        self.assertIsInstance(err_net, SupplierNetworkError)


class SupplierSyncIntegrationTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.admin_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    async def asyncSetUp(self) -> None:
        self.database_url = await prepare_test_database(self, "supplier_sync.db")
        self.encryption_key = generate_encryption_key()
        self.cipher = SecretCipher(self.encryption_key)
        self.adapter = _ControllableAdapter()
        self.created_bots: list[_FakeBot] = []

        def bot_factory(token: str) -> _FakeBot:
            bot = _FakeBot(token)
            self.created_bots.append(bot)
            return bot

        self.bot_factory = bot_factory

    def _create_test_client(self) -> TestClient:
        settings = AdminSettings(
            owner_id=42,
            email=ADMIN_EMAIL,
            password_hash=self.admin_hash,
            allowed_origins=(ORIGIN,),
            encryption_key=self.encryption_key,
        )
        app = create_app(
            settings,
            self.database_url,
            token_verifier=_e2e_token_verifier,
            bot_factory=self.bot_factory,
            webhook_base_url="",
            supplier_adapter_factory=lambda _p, _u, _k: self.adapter,
        )
        return TestClient(app)

    def _login(
        self, client: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD
    ) -> None:
        resp = client.post(
            "/api/admin/session",
            headers=HEADERS,
            json={"email": email, "password": password},
        )
        self.assertEqual(resp.status_code, 204)

    async def test_sync_service_resync_manual_override_reprice_and_restock(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            config_repo = BotConfigRepository(sessions)
            catalog_repo = CatalogRepository(sessions, bot_id=1)
            runtime = BotRuntimeManager(sessions, self.cipher, bot_factory=self.bot_factory)
            sync_service = SupplierSyncService(
                sessions, self.cipher, adapter_factory=lambda _p, _u, _k: self.adapter
            )

            async with sessions.begin() as session:
                bot = await session.get(BotInstance, 1)
                assert bot is not None
                bot.bot_token_encrypted = self.cipher.encrypt(
                    "123456:AAH_test_bot_token_1234567890"
                )
                bot.telegram_bot_id = 123456
                bot.telegram_username = "flagship_bot"
                bot.owner_telegram_id = 9001
                bot.status = "active"
                session.add(
                    PlatformUser(
                        id=1,
                        email="actor@example.test",
                        password_hash="hash",
                        display_name="Actor",
                        role="super_admin",
                    )
                )
                setting = await session.get(BotSetting, 1)
                if setting is None:
                    setting = BotSetting(bot_id=1, completion_templates={})
                    session.add(setting)
                setting.shop_name = "Flagship Shop"
                setting.telegram_support = "@sup"
                setting.markup_percent = 20
                setting.restock_notifications = True
                setting.chat_id_or_username = "-1001234567890"
                setting.topic_id = "77"

            source = await config_repo.create_supplier_source(
                1,
                name="Tổng Kho Gmail",
                provider_type="canboso_v2",
                api_url="https://supplier.example.test",
                api_key_encrypted=self.cipher.encrypt(SECRET_API_KEY),
            )
            assert source is not None

            # 1. Test connection error sets status="error", then recovery sets "connected"
            self.adapter.balance_error = SupplierAuthError("bad key")
            with self.assertRaises(SupplierAuthError):
                await sync_service.test_source(1, source.id)
            snapshot_err = await config_repo.get_bot_config(1)
            assert snapshot_err is not None
            self.assertEqual(snapshot_err.sources[0].status, "error")

            self.adapter.balance_error = None
            status, tested = await sync_service.test_source(1, source.id)
            self.assertEqual(status, SupplierSourceResultStatus.OK)
            assert tested is not None
            self.assertEqual(tested.status, "connected")
            self.assertEqual(tested.balance_vnd, 250_000)

            # 2. First sync creates category, products, audit, and sends restock alert
            self.adapter.products = [
                ExternalSupplierProduct(
                    external_id="ext-1",
                    name="ChatGPT Plus",
                    description="1 month",
                    product_type="account",
                    source_price_vnd=100_000,
                    stock_quantity=5,
                ),
                ExternalSupplierProduct(
                    external_id="ext-2",
                    name="Midjourney Pro",
                    description="Shared slot",
                    product_type="account",
                    source_price_vnd=50_000,
                    stock_quantity=0,
                ),
            ]
            status, res1 = await sync_service.sync_source(
                1, source.id, actor_user_id=1, notify_restock=True, bot_runtime=runtime
            )
            self.assertEqual(status, SupplierSourceResultStatus.OK)
            assert res1 is not None
            self.assertEqual(res1.created, 2)
            self.assertEqual(res1.updated, 0)
            self.assertEqual(res1.out_of_stock, 1)
            self.assertEqual(res1.total_remote, 2)
            self.assertEqual(res1.notifications_sent, 1)
            self.assertEqual(len(res1.restock_events), 1)  # only ext-1 has stock > 0
            self.assertEqual(res1.restock_events[0].name_vi, "ChatGPT Plus")
            self.assertEqual(len(self.created_bots), 1)
            self.assertEqual(len(self.created_bots[0].sent_messages), 1)
            sent = self.created_bots[0].sent_messages[0]
            self.assertEqual(sent.chat_id, -1001234567890)
            self.assertEqual(sent.message_thread_id, 77)
            self.assertIn("ChatGPT Plus", sent.text)
            self.assertIsNone(sent.reply_markup)

            page, total, _ = await catalog_repo.get_admin_product_page(
                offset=0, limit=20, is_visible=None, source_id=source.id
            )
            self.assertEqual(total, 2)
            by_ext = {row.product.external_product_id: row.product for row in page}
            self.assertEqual(by_ext["ext-1"].price_vnd, 120_000)  # 100k * 1.2
            self.assertEqual(by_ext["ext-2"].price_vnd, 60_000)  # 50k * 1.2

            # Merchant customizes ext-1 name & switches it to manual pricing
            async with sessions.begin() as session:
                p1 = await session.get(CatalogProduct, by_ext["ext-1"].id)
                assert p1 is not None
                p1.name_vi = "ChatGPT Plus VIP"
                p1.pricing_mode = "manual"
                p1.price_vnd = 155_000
                setting = await session.get(BotSetting, 1)
                setting.chat_id_or_username = ""
                setting.topic_id = ""

            # 3. Re-sync: ext-1 preserves custom name & manual price; ext-2 restocks 0->3; ext-3 missing? Wait ext-2 stays, let's drop ext-1?
            # Actually keep ext-1 with new source price 110_000, restock ext-2 0->3, and later drop ext-2.
            self.adapter.products = [
                ExternalSupplierProduct(
                    external_id="ext-1",
                    name="ChatGPT Plus Upstream",
                    description="Updated upstream",
                    product_type="account",
                    source_price_vnd=110_000,
                    stock_quantity=4,
                ),
                ExternalSupplierProduct(
                    external_id="ext-2",
                    name="Midjourney Pro",
                    description="Shared slot",
                    product_type="account",
                    source_price_vnd=50_000,
                    stock_quantity=3,
                ),
            ]
            _, res2 = await sync_service.sync_source(
                1, source.id, notify_restock=True, bot_runtime=runtime
            )
            assert res2 is not None
            self.assertEqual(res2.created, 0)
            self.assertEqual(res2.updated, 2)
            self.assertEqual(res2.out_of_stock, 0)
            self.assertEqual(len(res2.restock_events), 1)
            self.assertEqual(res2.restock_events[0].name_vi, "Midjourney Pro")
            self.assertFalse(res2.restock_events[0].is_new)
            restock = self.created_bots[0].sent_messages[-1]
            self.assertEqual(restock.chat_id, 9001)
            [[buy]] = restock.reply_markup.inline_keyboard
            self.assertEqual(buy.text, "🛒 Mua ngay")
            self.assertEqual(buy.callback_data, f"catalog:p:{by_ext['ext-2'].id}:0:0")

            page2, _, _ = await catalog_repo.get_admin_product_page(
                offset=0, limit=20, is_visible=None
            )
            by_ext2 = {row.product.external_product_id: row.product for row in page2}
            self.assertEqual(by_ext2["ext-1"].name_vi, "ChatGPT Plus VIP")
            self.assertEqual(by_ext2["ext-1"].price_vnd, 155_000)
            self.assertEqual(by_ext2["ext-1"].source_price_vnd, 110_000)

            # 4. save_bot_config changing markup_percent to 50 auto-reprices markup product (ext-2), not manual (ext-1)
            await config_repo.save_bot_config(
                1,
                owner_telegram_id=9001,
                shop_name="Flagship Shop",
                tagline="",
                banner_data_url=None,
                banner_file_name=None,
                telegram_support="@sup",
                zalo_support="",
                custom_support_message="",
                channel_link="",
                topic_id="77",
                chat_id_or_username="-1001234567890",
                markup_percent=50,
                base_currency="locale_default",
                sync_source_notifications=True,
                require_channel_join=False,
                restock_notifications=True,
                broadcast_mirroring=False,
                owner_order_alerts=True,
                show_api_key_button=True,
                completion_templates=None,
            )
            page3, _, _ = await catalog_repo.get_admin_product_page(
                offset=0, limit=20, is_visible=None
            )
            by_ext3 = {row.product.external_product_id: row.product for row in page3}
            self.assertEqual(by_ext3["ext-1"].price_vnd, 155_000)  # manual preserved
            self.assertEqual(by_ext3["ext-2"].price_vnd, 75_000)  # 50k * 1.5

            # 5. Missing remote product gets stock_quantity = 0
            self.adapter.products = [self.adapter.products[0]]
            _, res3 = await sync_service.sync_source(1, source.id, notify_restock=False)
            assert res3 is not None
            self.assertEqual(res3.out_of_stock, 1)
            ext2_row = await catalog_repo.get_admin_product(by_ext3["ext-2"].id)
            assert ext2_row is not None
            self.assertEqual(ext2_row.product.stock_quantity, 0)

            # Audit row recorded
            async with sessions() as session:
                audits = (
                    await session.scalars(
                        select(CatalogAdminAudit).where(
                            CatalogAdminAudit.bot_id == 1,
                            CatalogAdminAudit.entity_type == "supplier_source",
                        )
                    )
                ).all()
                self.assertEqual(len(audits), 3)

            await runtime.close()

    async def test_multi_polling_runner_auto_sync_cooldown(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            config_repo = BotConfigRepository(sessions)
            async with sessions.begin() as session:
                bot = await session.get(BotInstance, 1)
                assert bot is not None
                bot.status = "active"
            source = await config_repo.create_supplier_source(
                1,
                name="Supplier A",
                provider_type="canboso_v2",
                api_url="https://supplier.example.test",
                api_key_encrypted=self.cipher.encrypt(SECRET_API_KEY),
            )
            assert source is not None

            sync_service = SupplierSyncService(
                sessions, self.cipher, adapter_factory=lambda _p, _u, _k: self.adapter
            )
            runner = MultiPollingRunner(
                sessions,
                self.cipher,
                supplier_sync_interval=60.0,
                supplier_sync_service=sync_service,
                bot_factory=self.bot_factory,
            )

            self.adapter.balance_error = SupplierRateLimitError(retry_after=30)
            await runner.sync_suppliers_once()
            self.assertEqual(len(self.adapter.calls), 1)

            # Second immediate call skips because source is in 429 cooldown
            self.adapter.balance_error = None
            await runner.sync_suppliers_once()
            self.assertEqual(len(self.adapter.calls), 1)

            # Expiring cooldown allows sync to proceed
            runner._source_cooldown_until[source.id] = 0.0
            await runner.sync_suppliers_once()
            self.assertIn("list_products", self.adapter.calls)
            await runner.stop()

    async def test_auto_sync_catalog_toggle_controls_background_sync(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            config_repo = BotConfigRepository(sessions)
            async with sessions.begin() as session:
                bot = await session.get(BotInstance, 1)
                assert bot is not None
                bot.status = "active"
            source = await config_repo.create_supplier_source(
                1,
                name="Supplier Toggle",
                provider_type="canboso_v2",
                api_url="https://supplier.example.test",
                api_key_encrypted=self.cipher.encrypt(SECRET_API_KEY),
            )
            assert source is not None

            self.adapter.products = [
                ExternalSupplierProduct(
                    external_id="tog-1",
                    name="In Stock Item",
                    description="Available",
                    product_type="account",
                    source_price_vnd=100_000,
                    stock_quantity=4,
                ),
                ExternalSupplierProduct(
                    external_id="tog-2",
                    name="Zero Stock Item",
                    description="Depleted upstream",
                    product_type="account",
                    source_price_vnd=80_000,
                    stock_quantity=0,
                ),
            ]
            sync_service = SupplierSyncService(
                sessions, self.cipher, adapter_factory=lambda _p, _u, _k: self.adapter
            )
            runner = MultiPollingRunner(
                sessions,
                self.cipher,
                supplier_sync_interval=60.0,
                supplier_sync_service=sync_service,
                bot_factory=self.bot_factory,
            )

            # Default auto_sync_catalog=True includes source in auto-sync
            self.assertEqual(await sync_service.list_auto_sync_targets(), [(1, source.id)])
            await runner.sync_suppliers_once()
            self.assertEqual(self.adapter.calls, ["fetch_balance", "list_products"])

            # Turning off auto_sync_catalog skips background sync
            await config_repo.save_bot_config(
                1,
                owner_telegram_id=None,
                shop_name="Flagship",
                tagline="",
                banner_data_url=None,
                banner_file_name=None,
                telegram_support="",
                zalo_support="",
                custom_support_message="",
                channel_link="",
                topic_id="",
                chat_id_or_username="",
                markup_percent=None,
                base_currency="locale_default",
                sync_source_notifications=True,
                auto_sync_catalog=False,
                require_channel_join=False,
                restock_notifications=False,
                broadcast_mirroring=False,
                owner_order_alerts=True,
                show_api_key_button=True,
                completion_templates=None,
            )
            self.adapter.calls.clear()
            self.assertEqual(await sync_service.list_auto_sync_targets(), [])
            await runner.sync_suppliers_once()
            self.assertEqual(self.adapter.calls, [])

            # Manual sync still works and accurately counts upstream zero-stock items
            status, manual_res = await sync_service.sync_source(1, source.id)
            self.assertEqual(status, SupplierSourceResultStatus.OK)
            assert manual_res is not None
            self.assertEqual(manual_res.out_of_stock, 1)
            await runner.stop()

    def test_admin_api_test_sync_products_and_isolation(self) -> None:
        self.adapter.products = [
            ExternalSupplierProduct(
                external_id="api-item-1",
                name="Gemini Pro Key",
                description="API slot",
                product_type="account",
                source_price_vnd=100_000,
                stock_quantity=12,
            )
        ]
        with self._create_test_client() as client:
            self._login(client)
            # Create source on Bot 1
            src_resp = client.post(
                "/api/admin/bots/1/sources",
                headers=HEADERS,
                json={
                    "name": "Canboso Store",
                    "provider_type": "canboso_v2",
                    "api_url": "https://supplier.example.test",
                    "api_key": SECRET_API_KEY,
                },
            )
            self.assertEqual(src_resp.status_code, 201)
            source_id = src_resp.json()["id"]

            # Update markup_percent = 25 on Bot 1
            cfg_resp = client.get("/api/admin/bots/1/config")
            self.assertEqual(cfg_resp.status_code, 200)
            settings_payload = cfg_resp.json()["settings"]
            settings_payload["markup_percent"] = 25
            put_cfg = client.put("/api/admin/bots/1/config", headers=HEADERS, json=settings_payload)
            self.assertEqual(put_cfg.status_code, 200)

            # Test source
            test_resp = client.post(f"/api/admin/bots/1/sources/{source_id}/test", headers=HEADERS)
            self.assertEqual(test_resp.status_code, 200)
            self.assertEqual(test_resp.json()["balance_vnd"], 250_000)

            # Sync source
            sync_resp = client.post(f"/api/admin/bots/1/sources/{source_id}/sync", headers=HEADERS)
            self.assertEqual(sync_resp.status_code, 200)
            sync_data = sync_resp.json()
            self.assertEqual(sync_data["created"], 1)
            self.assertEqual(sync_data["total_remote"], 1)

            # Filter products by source_id
            prod_page = client.get("/api/admin/products", params={"source_id": source_id}).json()
            self.assertEqual(prod_page["total"], 1)
            item = prod_page["items"][0]
            self.assertEqual(item["source_id"], source_id)
            self.assertEqual(item["source_name"], "Canboso Store")
            self.assertEqual(item["pricing_mode"], "markup")
            self.assertEqual(item["stock_quantity"], 12)
            self.assertEqual(item["price_vnd"], 125_000)

            # PUT without stock_quantity preserves existing stock_quantity=12; switching to manual updates price
            edit_manual = client.put(
                f"/api/admin/products/{item['id']}",
                headers=HEADERS,
                json={
                    "category_id": item["category_id"],
                    "name_vi": item["name_vi"],
                    "name_en": item["name_en"],
                    "description_vi": item["description_vi"],
                    "description_en": item["description_en"],
                    "price_vnd": 140_000,
                    "sort_order": 0,
                    "pricing_mode": "manual",
                },
            )
            self.assertEqual(edit_manual.status_code, 200)
            self.assertEqual(edit_manual.json()["price_vnd"], 140_000)
            self.assertEqual(edit_manual.json()["stock_quantity"], 12)
            self.assertEqual(edit_manual.json()["pricing_mode"], "manual")

            # Switching back to markup recalculates from source_price_vnd (100k * 1.25 = 125k) & updates stock
            edit_markup = client.put(
                f"/api/admin/products/{item['id']}",
                headers=HEADERS,
                json={
                    "category_id": item["category_id"],
                    "name_vi": item["name_vi"],
                    "name_en": item["name_en"],
                    "description_vi": item["description_vi"],
                    "description_en": item["description_en"],
                    "price_vnd": 999_000,
                    "sort_order": 0,
                    "pricing_mode": "markup",
                    "stock_quantity": 20,
                },
            )
            self.assertEqual(edit_markup.status_code, 200)
            self.assertEqual(edit_markup.json()["price_vnd"], 125_000)
            self.assertEqual(edit_markup.json()["stock_quantity"], 20)
            self.assertEqual(edit_markup.json()["pricing_mode"], "markup")

            # Tenant isolation: create Tenant B owner & verify 404 on Bot 1's source test/sync
            tenant_b = client.post(
                "/api/admin/platform/tenants",
                headers=HEADERS,
                json={
                    "name": "Tenant B",
                    "slug": "tenant-b",
                    "max_bots": 2,
                    "owner_display_name": "Owner B",
                    "owner_email": OWNER_B_EMAIL,
                    "owner_password": OWNER_B_PASSWORD,
                },
            )
            self.assertEqual(tenant_b.status_code, 201)
            self._login(client, OWNER_B_EMAIL, OWNER_B_PASSWORD)
            self.assertEqual(
                client.post(
                    f"/api/admin/bots/1/sources/{source_id}/test", headers=HEADERS
                ).status_code,
                404,
            )
            self.assertEqual(
                client.post(
                    f"/api/admin/bots/1/sources/{source_id}/sync", headers=HEADERS
                ).status_code,
                404,
            )

    def test_admin_api_products_stock_filter_and_counts(self) -> None:
        self.adapter.products = [
            ExternalSupplierProduct(
                external_id="stock-pos",
                name="In Stock Synced",
                description="Available",
                product_type="account",
                source_price_vnd=100_000,
                stock_quantity=5,
            ),
            ExternalSupplierProduct(
                external_id="stock-zero",
                name="Out Of Stock Synced",
                description="Depleted",
                product_type="account",
                source_price_vnd=80_000,
                stock_quantity=0,
            ),
        ]
        with self._create_test_client() as client:
            self._login(client)
            src_resp = client.post(
                "/api/admin/bots/1/sources",
                headers=HEADERS,
                json={
                    "name": "Canboso Store",
                    "provider_type": "canboso_v2",
                    "api_url": "https://supplier.example.test",
                    "api_key": SECRET_API_KEY,
                },
            )
            self.assertEqual(src_resp.status_code, 201)
            source_id = src_resp.json()["id"]

            sync_resp = client.post(f"/api/admin/bots/1/sources/{source_id}/sync", headers=HEADERS)
            self.assertEqual(sync_resp.status_code, 200)

            synced_items = client.get("/api/admin/products").json()["items"]
            by_name = {item["name_en"]: item for item in synced_items}
            cat_id = synced_items[0]["category_id"]

            # Ensure one synced product is published (in_stock) and one is hidden (out_of_stock)
            self.assertEqual(
                client.put(
                    f"/api/admin/products/{by_name['Out Of Stock Synced']['id']}/visibility",
                    headers=HEADERS,
                    json={"is_visible": False},
                ).status_code,
                200,
            )

            # Create two manual products (stock_quantity=None): one hidden, one published
            manual_hidden = client.post(
                "/api/admin/products",
                headers=HEADERS,
                json={
                    "category_id": cat_id,
                    "name_vi": "Thủ công ẩn",
                    "name_en": "Manual Hidden",
                    "price_vnd": 50_000,
                },
            )
            self.assertEqual(manual_hidden.status_code, 201)
            manual_pub = client.post(
                "/api/admin/products",
                headers=HEADERS,
                json={
                    "category_id": cat_id,
                    "name_vi": "Thủ công hiện",
                    "name_en": "Manual Published",
                    "price_vnd": 60_000,
                },
            )
            self.assertEqual(manual_pub.status_code, 201)
            self.assertEqual(
                client.put(
                    f"/api/admin/products/{manual_pub.json()['id']}/visibility",
                    headers=HEADERS,
                    json={"is_visible": True},
                ).status_code,
                200,
            )

            all_page = client.get("/api/admin/products", params={"stock": "all"}).json()
            self.assertEqual(all_page["total"], 4)
            self.assertEqual(all_page["counts"], {"all": 4, "published": 2, "hidden": 2})

            in_stock_page = client.get("/api/admin/products", params={"stock": "in_stock"}).json()
            self.assertEqual(
                {item["name_en"] for item in in_stock_page["items"]},
                {"In Stock Synced", "Manual Hidden", "Manual Published"},
            )
            self.assertEqual(in_stock_page["total"], 3)
            self.assertEqual(in_stock_page["counts"], {"all": 3, "published": 2, "hidden": 1})

            in_stock_published = client.get(
                "/api/admin/products", params={"stock": "in_stock", "status": "published"}
            ).json()
            self.assertEqual(
                {item["name_en"] for item in in_stock_published["items"]},
                {"In Stock Synced", "Manual Published"},
            )
            self.assertEqual(in_stock_published["total"], 2)
            self.assertEqual(in_stock_published["counts"], {"all": 3, "published": 2, "hidden": 1})

            out_of_stock_page = client.get(
                "/api/admin/products", params={"stock": "out_of_stock"}
            ).json()
            self.assertEqual(
                [item["name_en"] for item in out_of_stock_page["items"]],
                ["Out Of Stock Synced"],
            )
            self.assertEqual(out_of_stock_page["total"], 1)
            self.assertEqual(out_of_stock_page["counts"], {"all": 1, "published": 0, "hidden": 1})

            self.assertEqual(
                client.get("/api/admin/products", params={"stock": "invalid"}).status_code,
                422,
            )

    async def test_telegram_catalog_shows_stock_badges_only_when_tracked(self) -> None:
        url = await prepare_test_database(self, "catalog_stock.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            users = AsyncMock(spec=LanguagePreferences)
            users.get_language.return_value = "vi"
            dispatcher = create_dispatcher(
                users,
                CatalogRepository(sessions, bot_id=1),
                bot_context=BotContext(bot_id=1, enabled_modules=("store",)),
            )
            async with sessions.begin() as session:
                cat = CatalogCategory(
                    bot_id=1, name_vi="🎬 Kho số", name_en="Digital", is_visible=True
                )
                session.add(cat)
                await session.flush()
                session.add_all(
                    [
                        CatalogProduct(
                            bot_id=1,
                            category_id=cat.id,
                            name_vi="Thủ công",
                            name_en="Manual",
                            price_vnd=50_500,
                            stock_quantity=None,
                            is_visible=True,
                        ),
                        CatalogProduct(
                            bot_id=1,
                            category_id=cat.id,
                            name_vi="Có sẵn gói nâng cấp cá nhân 30 ngày bảo hành đầy đủ",
                            name_en="In Stock",
                            price_vnd=100_000,
                            stock_quantity=5,
                            is_visible=True,
                        ),
                        CatalogProduct(
                            bot_id=1,
                            category_id=cat.id,
                            name_vi="Tạm hết",
                            name_en="Empty",
                            price_vnd=100_000,
                            stock_quantity=0,
                            is_visible=True,
                        ),
                    ]
                )

            async def dispatch(data: str) -> list[object]:
                update = {
                    "update_id": 1,
                    "callback_query": {
                        "id": "cb",
                        "from": {"id": 42, "is_bot": False, "first_name": "U"},
                        "chat_instance": "c",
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
                        await dispatcher.feed_raw_update(bot, update)
                        return [call.args[0] for call in telegram.await_args_list]

            _, cat_msg = await dispatch("menu:shop")
            assert isinstance(cat_msg, SendMessage)
            cat_btn: InlineKeyboardButton = cat_msg.reply_markup.inline_keyboard[0][0]
            _, prod_msg = await dispatch(cat_btn.callback_data)
            assert isinstance(prod_msg, EditMessageText)
            labels = [b.text for row in prod_msg.reply_markup.inline_keyboard for b in row]
            self.assertIn("🎬 Thủ công | 50,5k", labels)
            self.assertIn(
                "🎬 Có sẵn gói nâng cấp cá nhân 30 ngày bảo hành đầy đủ | 100k | 📦 5", labels
            )
            self.assertIn("❌ Tạm hết | 100k | 📦 0", labels)

            # Check detail views
            btn_in_stock = next(
                b
                for row in prod_msg.reply_markup.inline_keyboard
                for b in row
                if "Có sẵn" in b.text
            )
            _, detail_in_stock = await dispatch(btn_in_stock.callback_data)
            assert isinstance(detail_in_stock, SendMessage)
            self.assertIn("Tồn kho: 5", detail_in_stock.text)

            btn_empty = next(
                b
                for row in prod_msg.reply_markup.inline_keyboard
                for b in row
                if "Tạm hết" in b.text
            )
            _, detail_empty = await dispatch(btn_empty.callback_data)
            assert isinstance(detail_empty, SendMessage)
            self.assertIn("Tồn kho: Hết hàng", detail_empty.text)


class Migration0010Tests(IsolatedAsyncioTestCase):
    async def test_migration_0010_upgrade_and_downgrade(self) -> None:
        url = await prepare_test_database(self, "migration_0010.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )

                def _inspect_cols(sync_conn: Any) -> tuple[set[str], set[str]]:
                    inspector = inspect(sync_conn)
                    source_cols = {col["name"] for col in inspector.get_columns("supplier_sources")}
                    product_cols = {
                        col["name"] for col in inspector.get_columns("catalog_products")
                    }
                    return source_cols, product_cols

                source_cols, product_cols = await connection.run_sync(_inspect_cols)
                self.assertIn("category_rules", source_cols)
                self.assertIn("category_locked", product_cols)

            def _downgrade_to_0009(sync_conn: Any) -> None:
                alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
                alembic.attributes["connection"] = sync_conn
                command.downgrade(alembic, "0009_auto_sync_catalog")

            async with engine.begin() as connection:
                await connection.run_sync(_downgrade_to_0009)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0009_auto_sync_catalog",
                )

                def _inspect_after(sync_conn: Any) -> tuple[set[str], set[str]]:
                    inspector = inspect(sync_conn)
                    source_cols = {col["name"] for col in inspector.get_columns("supplier_sources")}
                    product_cols = {
                        col["name"] for col in inspector.get_columns("catalog_products")
                    }
                    return source_cols, product_cols

                source_after, product_after = await connection.run_sync(_inspect_after)
                self.assertNotIn("category_rules", source_after)
                self.assertNotIn("category_locked", product_after)

            await upgrade_database(engine)
            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )


class InternalSourceAdapterTests(IsolatedAsyncioTestCase):
    async def test_balance_catalog_and_url_normalization(self) -> None:
        requested_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested_urls.append(str(request.url))
            self.assertEqual(request.headers.get("X-Source-Api-Key"), SECRET_API_KEY)
            self.assertNotIn("key", request.url.params)
            if request.url.path == "/internal-source/v1/balance":
                return httpx.Response(
                    200,
                    json={
                        "balance": 450_000,
                        "currency": "VND",
                        "updatedAt": "2026-12-16T00:00:00Z",
                    },
                )
            if request.url.path == "/internal-source/v1/catalog":
                return httpx.Response(
                    200,
                    json={
                        "categories": [
                            {
                                "id": "cat-ai",
                                "name": "ChatGPT",
                                "parentId": "cat-root",
                                "parentName": "AI Tools",
                                "path": ["AI Tools", "ChatGPT"],
                                "icon": "🤖",
                                "position": 1,
                            },
                            {
                                "id": "cat-gmail",
                                "name": "📧 Gmail",
                                "icon": "📧",
                                "position": 2,
                            },
                        ],
                        "products": [
                            {
                                "id": "int-1",
                                "name": "  ChatGPT Plus Upgrade  ",
                                "description": "  Direct upgrade  ",
                                "price": 195_000,
                                "available": 12,
                                "sold": 34,
                                "categoryId": "cat-ai",
                                "position": 3,
                                "isUpgradeAccount": True,
                                "requiresCustomerEmail": True,
                            },
                            {
                                "id": "int-2",
                                "name": "Gmail 2015",
                                "price": {"amount": 2, "currency": "USD"},
                                "available": None,
                                "categoryId": "cat-gmail",
                                "position": 1,
                                "isUpgradeAccount": False,
                                "requiresCustomerEmail": False,
                            },
                            {"id": "", "name": "Invalid", "price": 1000},
                            {"id": "bad-price", "name": "Bad", "price": 0},
                        ],
                    },
                )
            return httpx.Response(404, json={"message": "not found"})

        for raw_url in (
            "https://internal.example.test/api/docs",
            "https://internal.example.test/api/docs-json/",
            "https://internal.example.test/internal-source/v1/",
        ):
            adapter = InternalSourceV1Adapter(
                raw_url,
                SECRET_API_KEY,
                usd_to_vnd_rate=25_000,
                transport=httpx.MockTransport(handler),
            )
            balance = await adapter.test_connection()
            self.assertEqual(balance.balance_vnd, 450_000)

        adapter = InternalSourceV1Adapter(
            "https://internal.example.test/api/docs-json",
            SECRET_API_KEY,
            usd_to_vnd_rate=25_000,
            transport=httpx.MockTransport(handler),
        )
        products = await adapter.list_products()
        self.assertEqual(len(products), 2)

        self.assertEqual(products[0].external_id, "int-1")
        self.assertEqual(products[0].name, "ChatGPT Plus Upgrade")
        self.assertEqual(products[0].product_type, "upgrade_account")
        self.assertEqual(products[0].source_price_vnd, 195_000)
        self.assertEqual(products[0].stock_quantity, 12)
        self.assertEqual(products[0].sold_count, 34)
        self.assertEqual(products[0].sort_order, 3)
        self.assertEqual(products[0].category_path, ("AI Tools", "ChatGPT"))
        self.assertEqual(products[0].category_icon, "🤖")
        self.assertEqual(products[0].category_name, "🤖 AI Tools › ChatGPT")
        self.assertEqual(
            products[0].purchase_requirements,
            {
                "is_upgrade_account": True,
                "requires_customer_email": True,
                "fields": ["email"],
            },
        )

        self.assertEqual(products[1].external_id, "int-2")
        self.assertEqual(products[1].source_price_vnd, 50_000)
        self.assertIsNone(products[1].stock_quantity)
        self.assertEqual(products[1].category_path, ("📧 Gmail",))
        self.assertEqual(products[1].category_name, "📧 Gmail")
        self.assertIsNone(products[1].purchase_requirements)
        self.assertTrue(
            all(
                url.startswith("https://internal.example.test/internal-source/v1/")
                for url in requested_urls
            )
        )

    async def test_error_mapping_and_secret_redaction(self) -> None:
        async def run_with_response(response_or_exc: httpx.Response | Exception) -> Exception:
            def handler(request: httpx.Request) -> httpx.Response:
                if isinstance(response_or_exc, Exception):
                    raise response_or_exc
                return response_or_exc

            adapter = InternalSourceV1Adapter(
                "https://internal.example.test",
                SECRET_API_KEY,
                transport=httpx.MockTransport(handler),
            )
            with self.assertRaises(SupplierError) as ctx:
                await adapter.fetch_balance()
            self.assertNotIn(SECRET_API_KEY, str(ctx.exception))
            return ctx.exception

        self.assertIsInstance(
            await run_with_response(httpx.Response(401, json={"error": "bad"})),
            SupplierAuthError,
        )
        self.assertIsInstance(
            await run_with_response(httpx.Response(403, json={"error": "forbidden"})),
            SupplierAuthError,
        )
        err_429 = await run_with_response(
            httpx.Response(429, headers={"Retry-After": "15"}, json={})
        )
        self.assertIsInstance(err_429, SupplierRateLimitError)
        self.assertEqual(err_429.retry_after, 15)

        dummy_req = httpx.Request("GET", "https://internal.example.test/internal-source/v1/balance")
        self.assertIsInstance(
            await run_with_response(httpx.ConnectError("boom", request=dummy_req)),
            SupplierNetworkError,
        )


class ProviderAutoDetectTests(IsolatedAsyncioTestCase):
    def test_candidate_providers_heuristic_order(self) -> None:
        self.assertEqual(
            candidate_providers_for_detection("https://api.canboso.vn", "abc_123"),
            ["canboso_v2", "internal_source_v1"],
        )
        self.assertEqual(
            candidate_providers_for_detection("https://supplier.example.test", "tgb_live_123"),
            ["canboso_v2", "internal_source_v1"],
        )
        self.assertEqual(
            candidate_providers_for_detection("https://shop.example.test", "src_live_123"),
            ["internal_source_v1", "canboso_v2"],
        )

    async def test_detect_supplier_provider_flows(self) -> None:
        probes: list[str] = []

        def factory_internal_ok(provider: str, _u: str, _k: str):
            probes.append(provider)
            if provider == "internal_source_v1":
                return _ControllableAdapter(
                    balance=SupplierBalance(
                        balance_vnd=111_000, raw_balance=111_000, currency="VND"
                    )
                )
            return _ControllableAdapter(balance_error=SupplierAuthError("wrong provider"))

        provider, balance = await detect_supplier_provider(
            "https://shop.example.test", "src_123", adapter_factory=factory_internal_ok
        )
        self.assertEqual(provider, "internal_source_v1")
        self.assertEqual(balance.balance_vnd, 111_000)
        self.assertEqual(probes, ["internal_source_v1"])

        probes.clear()

        def factory_canboso_fallback(provider: str, _u: str, _k: str):
            probes.append(provider)
            if provider == "internal_source_v1":
                return _ControllableAdapter(balance_error=SupplierAuthError("not internal"))
            return _ControllableAdapter(
                balance=SupplierBalance(balance_vnd=222_000, raw_balance=222_000, currency="VND")
            )

        provider2, balance2 = await detect_supplier_provider(
            "https://shop.example.test", "src_123", adapter_factory=factory_canboso_fallback
        )
        self.assertEqual(provider2, "canboso_v2")
        self.assertEqual(balance2.balance_vnd, 222_000)
        self.assertEqual(probes, ["internal_source_v1", "canboso_v2"])

        probes.clear()

        def factory_rate_limited(provider: str, _u: str, _k: str):
            probes.append(provider)
            return _ControllableAdapter(balance_error=SupplierRateLimitError(retry_after=25))

        with self.assertRaises(SupplierRateLimitError) as rl_ctx:
            await detect_supplier_provider(
                "https://shop.example.test", "src_123", adapter_factory=factory_rate_limited
            )
        self.assertEqual(rl_ctx.exception.retry_after, 25)
        self.assertEqual(probes, ["internal_source_v1"])

        probes.clear()

        def factory_all_fail(provider: str, _u: str, _k: str):
            probes.append(provider)
            return _ControllableAdapter(balance_error=SupplierNetworkError("down"))

        with self.assertRaises(SupplierError) as fail_ctx:
            await detect_supplier_provider(
                "https://api.canboso.vn", "tgb_123", adapter_factory=factory_all_fail
            )
        self.assertEqual(fail_ctx.exception.code, "supplier_autodetect_failed")
        self.assertEqual(fail_ctx.exception.status_code, 400)
        self.assertEqual(probes, ["canboso_v2", "internal_source_v1"])


class CategoryGroupingAndLockingTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.admin_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    async def asyncSetUp(self) -> None:
        self.database_url = await prepare_test_database(self, "grouping.db")
        self.encryption_key = generate_encryption_key()
        self.cipher = SecretCipher(self.encryption_key)
        self.adapters_by_provider: dict[str, _ControllableAdapter] = {}

    def _adapter_factory(self, provider_type: str, _url: str, _key: str):
        return self.adapters_by_provider[provider_type]

    def _create_test_client(self) -> TestClient:
        settings = AdminSettings(
            owner_id=42,
            email=ADMIN_EMAIL,
            password_hash=self.admin_hash,
            allowed_origins=(ORIGIN,),
            encryption_key=self.encryption_key,
        )
        app = create_app(
            settings,
            self.database_url,
            token_verifier=_e2e_token_verifier,
            webhook_base_url="",
            supplier_adapter_factory=self._adapter_factory,
        )
        return TestClient(app)

    def _login(
        self, client: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD
    ) -> None:
        resp = client.post(
            "/api/admin/session",
            headers=HEADERS,
            json={"email": email, "password": password},
        )
        self.assertEqual(resp.status_code, 204)

    def test_matching_rules_and_preset(self) -> None:
        rules = DIGITAL_AI_GROUPING_PRESET.rules
        self.assertEqual(len(rules), 61)
        for name in ("Gemini Pro", "Google One", "GG One"):
            rule = match_grouping_rule(name, "account", rules)
            self.assertEqual(rule.id, "google_one")
            self.assertEqual(rule.category_name_vi, "☁️ Google One")
            self.assertEqual(rule.category_name_en, "☁️ Google One")
        self.assertEqual(len({rule.id for rule in rules}), len(rules))
        self.assertEqual(
            match_grouping_rule("Gmail Random 2012", "account", rules).id,
            "gmail",
        )
        self.assertEqual(
            match_grouping_rule("ChatGPT Plus 1M", "account", rules).id,
            "chatgpt",
        )
        self.assertEqual(
            match_grouping_rule("Google Veo 3 Ultra", "account", rules).id,
            "veo3",
        )
        self.assertEqual(
            match_grouping_rule("Claude Pro Team", "account", rules).id,
            "claude",
        )
        self.assertEqual(
            match_grouping_rule("CapCut Pro PC", "account", rules).id,
            "capcut",
        )
        self.assertEqual(
            match_grouping_rule("Figma Edu Plan", "account", rules).id,
            "figma",
        )
        self.assertEqual(
            match_grouping_rule("Spotify Premium", "account", rules).id,
            "spotify",
        )
        self.assertEqual(
            match_grouping_rule("MUSE AI 2 TỶ TOKEN [REG @GMAIL.COM]", "account", rules).id,
            "muse_ai",
        )
        self.assertEqual(
            match_grouping_rule("[VIP] ChatGPT Plus (Gmail)", "account", rules).id,
            "chatgpt",
        )
        self.assertEqual(
            match_grouping_rule("Gmail random 7-10 ngày có trial ytb", "account", rules).id,
            "gmail",
        )
        self.assertEqual(
            match_grouping_rule("100M Credit API Codex 1 Tháng", "account", rules).id,
            "api_gpt",
        )
        self.assertEqual(
            match_grouping_rule("Adobe Express Premium", "account", rules).id,
            "adobe",
        )
        self.assertEqual(
            match_grouping_rule("Express VPN 1 Tháng", "account", rules).id,
            "express_vpn",
        )
        self.assertEqual(
            match_grouping_rule("KEY HMA AND/PC", "account", rules).id,
            "hma_vpn",
        )
        self.assertEqual(
            match_grouping_rule("Key Window 10/11 Pro", "account", rules).id,
            "windows",
        )
        self.assertEqual(
            match_grouping_rule("Custom Service", "upgrade_account", rules).id,
            "upgrade_account",
        )
        self.assertEqual(
            match_grouping_rule("Team Invite", "slot", rules).id,
            "shared_slot",
        )
        # Boundary safety: short <=3-char tokens must not match substrings inside words
        self.assertIsNone(match_grouping_rule("Rapid Service", "account", rules))
        self.assertIsNone(match_grouping_rule("Turkey Tool", "account", rules))
        self.assertIsNone(match_grouping_rule("Unknown Tool", "account", rules))

        dumped = dump_grouping_config(DIGITAL_AI_GROUPING_PRESET)
        reparsed = parse_grouping_config(dumped)
        self.assertEqual(reparsed, DIGITAL_AI_GROUPING_PRESET)
        self.assertIsNone(parse_grouping_config(None))

    async def test_3_tier_sync_locking_and_auto_sync_targets(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            config_repo = BotConfigRepository(sessions)
            catalog_repo = CatalogRepository(sessions, bot_id=1)

            async with sessions.begin() as session:
                bot = await session.get(BotInstance, 1)
                assert bot is not None
                bot.status = "active"

            self.adapters_by_provider["internal_source_v1"] = _ControllableAdapter(
                products=[
                    ExternalSupplierProduct(
                        external_id="tier1-native",
                        name="Gmail Aged",
                        description="Has native category",
                        product_type="account",
                        source_price_vnd=20_000,
                        stock_quantity=10,
                        category_name="🏛️ Native Gmail",
                        sort_order=5,
                    ),
                    ExternalSupplierProduct(
                        external_id="tier2-rule",
                        name="ChatGPT Plus",
                        description="No native category",
                        product_type="account",
                        source_price_vnd=150_000,
                        stock_quantity=5,
                    ),
                    ExternalSupplierProduct(
                        external_id="tier3-fallback",
                        name="Mystery Software",
                        description="Unmatched",
                        product_type="account",
                        source_price_vnd=50_000,
                        stock_quantity=2,
                    ),
                ]
            )
            self.adapters_by_provider["canboso_v2"] = _ControllableAdapter(
                balance_error=SupplierAuthError("nope")
            )

            source = await config_repo.create_supplier_source(
                1,
                name="Auto Source",
                provider_type="auto",
                api_url="https://internal.example.test",
                api_key_encrypted=self.cipher.encrypt(SECRET_API_KEY),
            )
            assert source is not None

            async with sessions.begin() as session:
                db_source = await session.get(type(source), source.id)
                assert db_source is not None
                db_source.category_rules = dump_grouping_config(
                    CategoryGroupingConfig(
                        fallback_category_vi="📦 Khác",
                        fallback_category_en="📦 Other",
                        rules=(
                            CategoryGroupingRule(
                                id="chatgpt",
                                category_name_vi="🤖 ChatGPT",
                                category_name_en="🤖 ChatGPT",
                                keywords=("chatgpt",),
                            ),
                        ),
                    )
                )

            sync_service = SupplierSyncService(
                sessions, self.cipher, adapter_factory=self._adapter_factory
            )
            status, res = await sync_service.sync_source(1, source.id, notify_restock=False)
            self.assertEqual(status, SupplierSourceResultStatus.OK)
            assert res is not None
            self.assertEqual(res.source.provider_type, "internal_source_v1")
            self.assertIn((1, source.id), await sync_service.list_auto_sync_targets())

            page, _, _ = await catalog_repo.get_admin_product_page(
                offset=0, limit=20, is_visible=None, source_id=source.id
            )
            by_ext = {row.product.external_product_id: row for row in page}
            self.assertEqual(by_ext["tier1-native"].category_name_en, "🏛️ Native Gmail")
            self.assertEqual(by_ext["tier1-native"].product.sort_order, 5)
            self.assertEqual(by_ext["tier2-rule"].category_name_en, "🤖 ChatGPT")
            self.assertEqual(by_ext["tier3-fallback"].category_name_en, "📦 Other")

            # Manually move tier2-rule to another category -> locks it
            custom_cat_id = await catalog_repo.save_category(
                CategoryChange(
                    CategoryOperation.CREATE,
                    name_vi="Manual VIP",
                    name_en="Manual VIP",
                    sort_order=0,
                )
            )
            assert custom_cat_id is not None
            moved_product = by_ext["tier2-rule"].product
            save_status, _ = await catalog_repo.save_product(
                ProductChange(
                    ProductOperation.EDIT,
                    product_id=moved_product.id,
                    category_id=custom_cat_id,
                    name_vi=moved_product.name_vi,
                    name_en=moved_product.name_en,
                    description_vi=moved_product.description_vi,
                    description_en=moved_product.description_en,
                    price_vnd=moved_product.price_vnd,
                    sort_order=moved_product.sort_order,
                )
            )
            self.assertEqual(save_status, ProductSaveStatus.SAVED)

            # Re-sync preserves locked category_id on tier2-rule
            await sync_service.sync_source(1, source.id, notify_restock=False)
            refreshed_row = await catalog_repo.get_admin_product(moved_product.id)
            assert refreshed_row is not None
            self.assertTrue(refreshed_row.product.category_locked)
            self.assertEqual(refreshed_row.product.category_id, custom_cat_id)

    def test_admin_api_autodetect_grouping_preset_preview_apply_and_isolation(self) -> None:
        self.adapters_by_provider["internal_source_v1"] = _ControllableAdapter(
            balance=SupplierBalance(balance_vnd=333_000, raw_balance=333_000, currency="VND"),
            products=[
                ExternalSupplierProduct(
                    external_id="g-1",
                    name="Gmail 2014",
                    description="Aged",
                    product_type="account",
                    source_price_vnd=15_000,
                    stock_quantity=10,
                ),
                ExternalSupplierProduct(
                    external_id="c-1",
                    name="ChatGPT Plus",
                    description="Plus",
                    product_type="account",
                    source_price_vnd=180_000,
                    stock_quantity=5,
                ),
                ExternalSupplierProduct(
                    external_id="u-1",
                    name="Mystery Gift",
                    description="Other",
                    product_type="account",
                    source_price_vnd=40_000,
                    stock_quantity=2,
                ),
            ],
        )
        self.adapters_by_provider["canboso_v2"] = _ControllableAdapter(
            balance_error=SupplierAuthError("bad")
        )

        with self._create_test_client() as client:
            self._login(client)

            # 1. Auto-detect on POST /sources resolves internal_source_v1 & balance
            src_resp = client.post(
                "/api/admin/bots/1/sources",
                headers=HEADERS,
                json={
                    "name": "Auto Detected Shop",
                    "provider_type": "auto",
                    "api_url": "https://shop.example.test",
                    "api_key": "src_live_abc",
                },
            )
            self.assertEqual(src_resp.status_code, 201)
            src_data = src_resp.json()
            self.assertEqual(src_data["provider_type"], "internal_source_v1")
            self.assertEqual(src_data["balance_vnd"], 333_000)
            self.assertEqual(src_data["status"], "connected")
            source_id = src_data["id"]

            # 2. Failed auto-detect on POST /sources stores provider_type="auto" cleanly,
            #    and POST /test returns 400 supplier_autodetect_failed
            self.adapters_by_provider["internal_source_v1"].balance_error = SupplierAuthError("bad")
            src_fail = client.post(
                "/api/admin/bots/1/sources",
                headers=HEADERS,
                json={
                    "name": "Unresolved Shop",
                    "provider_type": "auto",
                    "api_url": "https://unknown.example.test",
                    "api_key": "bad_key",
                },
            )
            self.assertEqual(src_fail.status_code, 201)
            self.assertEqual(src_fail.json()["provider_type"], "auto")
            test_fail = client.post(
                f"/api/admin/bots/1/sources/{src_fail.json()['id']}/test",
                headers=HEADERS,
            )
            self.assertEqual(test_fail.status_code, 400)
            self.assertEqual(test_fail.json(), {"detail": "supplier_autodetect_failed"})
            self.adapters_by_provider["internal_source_v1"].balance_error = None

            # 3. Sync products on resolved source
            sync_resp = client.post(f"/api/admin/bots/1/sources/{source_id}/sync", headers=HEADERS)
            self.assertEqual(sync_resp.status_code, 200)
            self.assertEqual(sync_resp.json()["created"], 3)

            # 4. Lock one product by moving it to a manual category via PUT /api/admin/products/{id}
            cat_resp = client.post(
                "/api/admin/categories",
                headers=HEADERS,
                json={"name_vi": "VIP Manual", "name_en": "VIP Manual", "sort_order": 0},
            )
            self.assertEqual(cat_resp.status_code, 201)
            vip_cat_id = cat_resp.json()["id"]

            prod_page = client.get("/api/admin/products", params={"source_id": source_id}).json()
            gmail_item = next(p for p in prod_page["items"] if p["external_product_id"] == "g-1")
            self.assertFalse(gmail_item["category_locked"])

            move_resp = client.put(
                f"/api/admin/products/{gmail_item['id']}",
                headers=HEADERS,
                json={
                    "category_id": vip_cat_id,
                    "name_vi": gmail_item["name_vi"],
                    "name_en": gmail_item["name_en"],
                    "description_vi": gmail_item["description_vi"],
                    "description_en": gmail_item["description_en"],
                    "price_vnd": gmail_item["price_vnd"],
                    "sort_order": gmail_item["sort_order"],
                },
            )
            self.assertEqual(move_resp.status_code, 200)
            self.assertTrue(move_resp.json()["category_locked"])

            # 5. GET grouping preset
            preset_resp = client.get("/api/admin/bots/1/sources/grouping-preset")
            self.assertEqual(preset_resp.status_code, 200)
            preset = preset_resp.json()
            self.assertEqual(len(preset["rules"]), len(DIGITAL_AI_GROUPING_PRESET.rules))

            # 6. Preview grouping
            preview_resp = client.post(
                f"/api/admin/bots/1/sources/{source_id}/grouping/preview",
                headers=HEADERS,
                json=preset,
            )
            self.assertEqual(preview_resp.status_code, 200)
            preview = preview_resp.json()
            self.assertEqual(preview["total_products"], 3)
            self.assertEqual(preview["locked_count"], 1)
            self.assertEqual(preview["unmatched_count"], 1)
            self.assertEqual(len(preview["buckets"]), 2)
            self.assertEqual(preview["buckets"][0]["category_name_en"], "🤖 ChatGPT")
            self.assertFalse(preview["buckets"][0]["is_fallback"])
            self.assertTrue(preview["buckets"][1]["is_fallback"])

            # 7. Apply grouping
            apply_resp = client.post(
                f"/api/admin/bots/1/sources/{source_id}/grouping/apply",
                headers=HEADERS,
                json=preset,
            )
            self.assertEqual(apply_resp.status_code, 200)
            applied = apply_resp.json()
            self.assertEqual(applied["moved_count"], 2)
            self.assertEqual(applied["locked_count"], 1)
            self.assertEqual(applied["categories_created"], 2)
            self.assertIsNotNone(applied["source"]["category_rules"])

            # Verify locked product stayed in VIP Manual while unlocked moved
            after_page = client.get("/api/admin/products", params={"source_id": source_id}).json()
            by_ext_after = {p["external_product_id"]: p for p in after_page["items"]}
            self.assertEqual(by_ext_after["g-1"]["category_id"], vip_cat_id)
            self.assertEqual(by_ext_after["c-1"]["category_name_en"], "🤖 ChatGPT")
            self.assertEqual(by_ext_after["u-1"]["category_name_en"], "📦 Other Products")

            # 8. Cross-tenant isolation (404 on preset, preview, apply)
            tenant_b = client.post(
                "/api/admin/platform/tenants",
                headers=HEADERS,
                json={
                    "name": "Tenant B",
                    "slug": "tenant-b",
                    "max_bots": 2,
                    "owner_display_name": "Owner B",
                    "owner_email": OWNER_B_EMAIL,
                    "owner_password": OWNER_B_PASSWORD,
                },
            )
            self.assertEqual(tenant_b.status_code, 201)
            self._login(client, OWNER_B_EMAIL, OWNER_B_PASSWORD)
            self.assertEqual(
                client.get("/api/admin/bots/1/sources/grouping-preset").status_code,
                404,
            )
            self.assertEqual(
                client.post(
                    f"/api/admin/bots/1/sources/{source_id}/grouping/preview",
                    headers=HEADERS,
                    json=preset,
                ).status_code,
                404,
            )
            self.assertEqual(
                client.post(
                    f"/api/admin/bots/1/sources/{source_id}/grouping/apply",
                    headers=HEADERS,
                    json=preset,
                ).status_code,
                404,
            )
