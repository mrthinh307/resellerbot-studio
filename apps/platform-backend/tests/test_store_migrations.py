from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase

from alembic import command
from alembic.config import Config
from db_helpers import prepare_test_database
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import config as app_config
from resellerbot_studio.db.bot_config import BotConfigRepository, SupplierSourceResultStatus
from resellerbot_studio.db.catalog import (
    CatalogRepository,
    CategoryDeleteResult,
    ProductDeleteResult,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import LATEST_MIGRATION_REVISION, upgrade_database
from resellerbot_studio.db.models import (
    BankEvent,
    BotBankSetting,
    BotWallet,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    StoreAuditEvent,
    SupplierPurchase,
    WalletTopup,
    WalletTransaction,
)
from resellerbot_studio.db.platform import BotDeleteStatus, PlatformRepository


def _upgrade_to(sync_conn, revision: str) -> None:
    alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
    alembic.attributes["connection"] = sync_conn
    command.upgrade(alembic, revision)


def _downgrade_to(sync_conn, revision: str) -> None:
    alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
    alembic.attributes["connection"] = sync_conn
    command.downgrade(alembic, revision)


class StoreMigrationsTests(IsolatedAsyncioTestCase):
    async def test_upgrade_from_0011_backfills_fulfillment_mode_and_isolates_tenants(self) -> None:
        url = await prepare_test_database(self, "store_backfill.db")
        async with database_engine(url) as engine:
            async with engine.begin() as conn:
                await conn.run_sync(_upgrade_to, "0011_category_grid_settings")
                await conn.execute(
                    text(
                        "INSERT INTO tenants (id, slug, name, status, max_bots) "
                        "VALUES (2, 'tenant-b', 'Tenant B', 'active', 2)"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO bots (id, tenant_id, name, slug, status, enabled_modules) "
                        "VALUES (2, 2, 'Bot B', 'bot-b', 'draft', '[\"store\"]')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO catalog_categories (id, bot_id, name_vi, name_en, is_visible) "
                        "VALUES (10, 1, 'Cat A', 'Cat A', TRUE), (20, 2, 'Cat B', 'Cat B', TRUE)"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO supplier_sources "
                        "(id, bot_id, name, provider_type, api_url, api_key_encrypted, status) "
                        "VALUES "
                        "(100, 1, 'Src A', 'canboso_v2', 'https://a.example', 'enc_a', 'connected'), "
                        "(200, 2, 'Src B', 'canboso_v2', 'https://b.example', 'enc_b', 'connected')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO catalog_products "
                        "(id, bot_id, category_id, source_id, external_product_id, name_vi, name_en, price_vnd, is_visible) "
                        "VALUES "
                        "(1, 1, 10, NULL, NULL, 'Legacy Self', 'Legacy Self', 50000, TRUE), "
                        "(2, 1, 10, 100, 'ext-2', 'Valid Supplier', 'Valid Supplier', 60000, TRUE), "
                        "(3, 1, 10, NULL, 'ext-3', 'Detached', 'Detached', 70000, TRUE), "
                        "(4, 1, 10, 200, 'ext-4', 'CrossBot Src', 'CrossBot Src', 80000, TRUE), "
                        "(5, 2, 20, 200, 'ext-5', 'TenantB Supplier', 'TenantB Supplier', 90000, TRUE)"
                    )
                )

            await upgrade_database(engine)

            async with engine.connect() as conn:
                self.assertEqual(
                    await conn.scalar(text("SELECT version_num FROM alembic_version")),
                    LATEST_MIGRATION_REVISION,
                )
                self.assertEqual(LATEST_MIGRATION_REVISION, "0017_allow_zero_price")
                rows = (
                    await conn.execute(
                        text("SELECT id, fulfillment_mode FROM catalog_products ORDER BY id")
                    )
                ).all()
                self.assertEqual(
                    list(rows),
                    [
                        (1, "unconfigured"),
                        (2, "supplier"),
                        (3, "unconfigured"),
                        (4, "unconfigured"),
                        (5, "supplier"),
                    ],
                )

                tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
                self.assertTrue(
                    {
                        "bot_wallets",
                        "wallet_transactions",
                        "store_audit_events",
                        "checkout_sessions",
                        "orders",
                        "inventory_items",
                        "supplier_purchases",
                        "store_jobs",
                        "bot_bank_settings",
                        "wallet_topups",
                        "bank_events",
                    }.issubset(tables)
                )

    async def test_immutability_triggers_cross_bot_fks_and_bank_uniqueness(self) -> None:
        url = await prepare_test_database(self, "store_constraints.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine, expire_on_commit=False)

            async with sessions.begin() as session:
                platform = PlatformRepository(sessions)
                await platform.create_tenant_with_owner(
                    name="Tenant 2",
                    slug="tenant-2",
                    max_bots=2,
                    owner_email="t2@example.com",
                    owner_password_hash="hash",
                    owner_display_name="Owner 2",
                )
                cat1 = CatalogCategory(bot_id=1, name_vi="C1", name_en="C1", is_visible=True)
                session.add(cat1)
                await session.flush()
                prod1 = CatalogProduct(
                    bot_id=1,
                    category_id=cat1.id,
                    name_vi="P1",
                    name_en="P1",
                    price_vnd=50_000,
                    fulfillment_mode="inventory",
                    is_visible=True,
                )
                session.add(prod1)
                session.add(
                    BotWallet(
                        bot_id=1,
                        telegram_user_id=9001,
                        balance_vnd=100_000,
                        deposit_code="ABCD1234",
                        last_entry_seq=1,
                    )
                )
                await session.flush()
                session.add(
                    WalletTransaction(
                        bot_id=1,
                        telegram_user_id=9001,
                        seq=1,
                        kind="deposit",
                        delta_vnd=100_000,
                        balance_after_vnd=100_000,
                        idempotency_key="dep-1",
                        request_fingerprint="fp-1",
                        ref_type="topup",
                        ref_id="1",
                        actor_kind="webhook",
                        actor_id="sepay",
                        reason="topup",
                    )
                )
                session.add(
                    StoreAuditEvent(
                        bot_id=1,
                        actor_kind="admin_web",
                        actor_id="1",
                        action="test_action",
                        entity_type="wallet",
                        entity_id="9001",
                        reason_code="ok",
                        delta_vnd=100_000,
                    )
                )
                prod1_id = prod1.id

            # Create bot 2 under tenant 2
            platform = PlatformRepository(sessions)
            _, bot2_with_counts = await platform.create_bot(
                2,
                name="Bot 2",
                slug="bot-2",
                bot_token_encrypted=None,
                owner_telegram_id=None,
                status="draft",
                webhook_secret="secret2",
            )
            assert bot2_with_counts is not None
            bot2_id = bot2_with_counts.bot.id

            # Immutability triggers block UPDATE and DELETE on wallet_transactions & store_audit_events
            for sql in (
                "UPDATE wallet_transactions SET reason = 'tampered'",
                "DELETE FROM wallet_transactions",
                "UPDATE store_audit_events SET reason_code = 'tampered'",
                "DELETE FROM store_audit_events",
            ):
                with self.subTest(sql=sql):
                    with self.assertRaises((IntegrityError, ProgrammingError)) as exc_ctx:
                        async with engine.begin() as conn:
                            await conn.execute(text(sql))
                    self.assertIn("append-only", str(exc_ctx.exception))

            # Cross-bot composite FK rejected on inventory_items (bot 2 referencing bot 1 product)
            with self.assertRaises(IntegrityError):
                async with sessions.begin() as session:
                    session.add(
                        InventoryItem(
                            bot_id=bot2_id,
                            product_id=prod1_id,
                            batch_key="b1",
                            payload_encrypted="enc",
                            payload_hmac="hmac1",
                            unit_cost_vnd=1000,
                            status="available",
                        )
                    )

            # Bank account uniqueness per (environment, normalized_account), multiple NULLs allowed
            async with sessions.begin() as session:
                session.add(
                    BotBankSetting(
                        bot_id=1,
                        provider="sepay",
                        environment="live",
                        bank_code="VCB",
                        account_number="0123456789",
                        account_name="Shop A",
                        normalized_account="VCB:0123456789",
                    )
                )
            with self.assertRaises(IntegrityError):
                async with sessions.begin() as session:
                    session.add(
                        BotBankSetting(
                            bot_id=bot2_id,
                            provider="sepay",
                            environment="live",
                            bank_code="VCB",
                            account_number="0123456789",
                            account_name="Shop B",
                            normalized_account="VCB:0123456789",
                        )
                    )

            # Test NULL normalized_account allowed for both bots? Wait: bot 1 already has a row;
            # update bot 1 to NULL and insert bot 2 with NULL in same env -> allowed.
            async with sessions.begin() as session:
                b1 = await session.get(BotBankSetting, 1)
                assert b1 is not None
                b1.normalized_account = None
                session.add(
                    BotBankSetting(
                        bot_id=bot2_id,
                        provider="sepay",
                        environment="live",
                        bank_code="",
                        account_number="",
                        account_name="",
                        normalized_account=None,
                    )
                )

    async def test_deletion_guards_and_downgrade_reupgrade(self) -> None:
        url = await prepare_test_database(self, "store_delete_guards.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            platform = PlatformRepository(sessions)
            bot_config = BotConfigRepository(sessions)
            catalog = CatalogRepository(sessions)

            await platform.create_tenant_with_owner(
                name="Tenant G",
                slug="tenant-g",
                max_bots=2,
                owner_email="g@example.com",
                owner_password_hash="hash",
                owner_display_name="Owner G",
            )
            _, bot2_info = await platform.create_bot(
                2,
                name="Bot G",
                slug="bot-g",
                bot_token_encrypted=None,
                owner_telegram_id=None,
                status="draft",
                webhook_secret="sec_g",
            )
            assert bot2_info is not None
            bot2_id = bot2_info.bot.id

            source = await bot_config.create_supplier_source(
                bot2_id,
                name="Src G",
                provider_type="canboso_v2",
                api_url="https://src.example",
                api_key_encrypted="enc_key",
            )
            assert source is not None

            async with sessions.begin() as session:
                cat = CatalogCategory(bot_id=bot2_id, name_vi="CG", name_en="CG", is_visible=True)
                session.add(cat)
                await session.flush()
                prod = CatalogProduct(
                    bot_id=bot2_id,
                    category_id=cat.id,
                    source_id=source.id,
                    name_vi="PG",
                    name_en="PG",
                    price_vnd=50_000,
                    fulfillment_mode="supplier",
                    is_visible=True,
                )
                session.add(prod)
                session.add(
                    BotWallet(
                        bot_id=bot2_id,
                        telegram_user_id=777,
                        balance_vnd=50_000,
                        deposit_code="WCODE123",
                    )
                )
                await session.flush()
                now = datetime.now(UTC)
                order = Order(
                    bot_id=bot2_id,
                    order_code="ORD-G1",
                    confirmation_id="CONF-G1",
                    telegram_user_id=777,
                    product_id_snapshot=prod.id,
                    product_name_vi="PG",
                    product_name_en="PG",
                    fulfillment_mode="supplier",
                    source_origin="supplier",
                    source_provider="canboso_v2",
                    source_id_snapshot=source.id,
                    source_id=source.id,
                    external_product_id="ext-g1",
                    quantity=1,
                    unit_price_vnd=50_000,
                    total_vnd=50_000,
                    exchange_rate=25_000,
                    base_currency="locale_default",
                    display_currency="VND",
                    display_amount="50000",
                    locale="vi",
                    status="processing",
                    paid_at=now,
                )
                session.add(order)
                await session.flush()
                session.add(
                    SupplierPurchase(
                        bot_id=bot2_id,
                        order_id=order.id,
                        source_id=source.id,
                        provider_type="canboso_v2",
                        external_idempotency_key="ext-idem-1",
                        request_fingerprint="fp-g1",
                        status="pending",
                    )
                )
                session.add(
                    InventoryItem(
                        bot_id=bot2_id,
                        product_id=prod.id,
                        batch_key="batch-1",
                        payload_encrypted="enc-payload",
                        payload_hmac="hmac-g1",
                        unit_cost_vnd=10_000,
                        status="available",
                    )
                )
                session.add(
                    WalletTopup(
                        bot_id=bot2_id,
                        telegram_user_id=777,
                        request_key="rk-1",
                        full_code="NPWCODE123ABCD1234",
                        expected_vnd=50_000,
                        environment="test",
                        bank_code="VCB",
                        account_number="123",
                        account_name="Shop",
                        status="pending",
                        expires_at=now,
                    )
                )
                await session.flush()
                session.add(
                    BankEvent(
                        bot_id=bot2_id,
                        provider="sepay",
                        environment="test",
                        provider_transaction_id="tx-1",
                        payload_hash="ph-1",
                        amount_vnd=50_000,
                        transferred_at=now,
                        status="needs_review",
                    )
                )
                cat_id, prod_id = cat.id, prod.id

            self.assertEqual(
                await platform.delete_bot(bot2_id),
                BotDeleteStatus.HAS_STORE_DATA,
            )
            self.assertEqual(
                await bot_config.delete_supplier_source(bot2_id, source.id),
                SupplierSourceResultStatus.SOURCE_IN_USE,
            )
            self.assertEqual(
                await catalog.for_bot(bot2_id).delete_product(prod_id),
                ProductDeleteResult.HAS_STORE_DATA,
            )
            self.assertEqual(
                await catalog.for_bot(bot2_id).delete_products((prod_id,)),
                ProductDeleteResult.HAS_STORE_DATA,
            )
            self.assertEqual(
                await catalog.for_bot(bot2_id).delete_category(cat_id),
                CategoryDeleteResult.HAS_STORE_DATA,
            )

            # Downgrade back to 0011 and re-upgrade cleanly.
            # SQLite ignores PRAGMA foreign_keys=OFF inside a transaction, so match upgrade_database.
            async with engine.connect() as conn:
                if engine.dialect.name == "sqlite":
                    raw_conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
                    await raw_conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
                    try:
                        await raw_conn.run_sync(_downgrade_to, "0011_category_grid_settings")
                    finally:
                        await raw_conn.exec_driver_sql("PRAGMA foreign_keys=ON")
                else:
                    async with conn.begin():
                        await conn.run_sync(_downgrade_to, "0011_category_grid_settings")
            async with engine.connect() as conn:
                self.assertEqual(
                    await conn.scalar(text("SELECT version_num FROM alembic_version")),
                    "0011_category_grid_settings",
                )
                tables_after = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
                self.assertNotIn("wallet_transactions", tables_after)
                self.assertNotIn("orders", tables_after)
                self.assertNotIn("bank_events", tables_after)

            await upgrade_database(engine)
            async with engine.connect() as conn:
                self.assertEqual(
                    await conn.scalar(text("SELECT version_num FROM alembic_version")),
                    LATEST_MIGRATION_REVISION,
                )
