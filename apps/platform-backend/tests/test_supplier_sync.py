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

from telebot_studio import __main__ as cli_main
from telebot_studio import config as app_config
from telebot_studio.admin_api.app import create_app
from telebot_studio.admin_api.settings import AdminSettings
from telebot_studio.bot.context import BotContext
from telebot_studio.bot.dispatcher import create_dispatcher
from telebot_studio.bot.runtime import BotRuntimeManager, MultiPollingRunner
from telebot_studio.db.bot_config import BotConfigRepository, SupplierSourceResultStatus
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.db.engine import database_engine
from telebot_studio.db.migrations import upgrade_database
from telebot_studio.db.models import (
    BotInstance,
    BotSetting,
    CatalogAdminAudit,
    CatalogCategory,
    CatalogProduct,
    PlatformUser,
)
from telebot_studio.security import generate_encryption_key
from telebot_studio.security.secrets import SecretCipher
from telebot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    SupplierRateLimitError,
)
from telebot_studio.suppliers.canboso import CanbosoV2Adapter
from telebot_studio.suppliers.pricing import calculate_reseller_price_vnd
from telebot_studio.suppliers.sync import SupplierSyncService
from telebot_studio.user_language import LanguagePreferences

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
                    "0007_supplier_catalog_sync",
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
            self.assertEqual(len(res2.restock_events), 1)
            self.assertEqual(res2.restock_events[0].name_vi, "Midjourney Pro")
            self.assertFalse(res2.restock_events[0].is_new)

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
                    bot_id=1, name_vi="Kho số", name_en="Digital", is_visible=True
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
                            price_vnd=50_000,
                            stock_quantity=None,
                            is_visible=True,
                        ),
                        CatalogProduct(
                            bot_id=1,
                            category_id=cat.id,
                            name_vi="Có sẵn",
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
            self.assertIn("Thủ công · 50.000 VND", labels)
            self.assertIn("Có sẵn · 100.000 VND · Tồn kho: 5", labels)
            self.assertIn("Tạm hết · 100.000 VND · Hết hàng", labels)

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
