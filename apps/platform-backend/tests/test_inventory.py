import asyncio
from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    ProductChange,
    ProductOperation,
)
from resellerbot_studio.db.catalog import (
    CatalogRepository,
    CategoryDeleteResult,
    ProductDeleteResult,
    ProductSaveStatus,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import (
    MAX_IMPORT_LINES,
    MAX_LINE_BYTES,
    InventoryInsufficientError,
    InventoryModeError,
    InventoryValidationError,
    available_count,
    get_inventory_summary,
    import_items,
    mark_reserved_sold,
    payload_hmac,
    release_reserved_items,
    reserve_items,
)
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BotInstance,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    StoreAuditEvent,
    SupplierSource,
)
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.wallets import get_or_create_wallet
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.inventory import InventoryService
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.suppliers.sync import ensure_detached_products_unconfigured


class InventoryTests(IsolatedAsyncioTestCase):
    async def _setup(self, filename: str):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        key = generate_encryption_key()
        cipher = SecretCipher(key)

        platform = PlatformRepository(sessions)
        await platform.create_tenant_with_owner(
            name="Tenant B",
            slug="tenant-b",
            max_bots=2,
            owner_email="ownerb@example.test",
            owner_password_hash="hash",
            owner_display_name="Owner B",
        )
        _, bot2 = await platform.create_bot(
            2,
            name="Bot B",
            slug="bot-b",
            bot_token_encrypted=None,
            owner_telegram_id=None,
            status="active",
            webhook_secret="secret-b",
        )
        assert bot2 is not None
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        scope2 = StoreScope(bot_id=bot2.bot.id, tenant_id=2, actor_kind="admin_web", actor_id="2")

        async with sessions.begin() as session:
            bot1 = await session.get(BotInstance, 1)
            assert bot1 is not None
            bot1.status = "active"
            bot1.enabled_modules = ["store"]
            bot2_row = await session.get(BotInstance, bot2.bot.id)
            assert bot2_row is not None
            bot2_row.enabled_modules = ["store"]

            cat1 = CatalogCategory(
                bot_id=1, name_vi="Kho riêng", name_en="Own Stock", is_visible=True
            )
            cat2 = CatalogCategory(
                bot_id=bot2.bot.id, name_vi="Kho B", name_en="Stock B", is_visible=True
            )
            session.add_all([cat1, cat2])
            await session.flush()

            prod_inv = CatalogProduct(
                bot_id=1,
                category_id=cat1.id,
                name_vi="Key Windows",
                name_en="Windows Key",
                price_vnd=100_000,
                stock_quantity=999,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            prod_manual = CatalogProduct(
                bot_id=1,
                category_id=cat1.id,
                name_vi="Dịch vụ tay",
                name_en="Manual Service",
                price_vnd=50_000,
                stock_quantity=None,
                fulfillment_mode="manual",
                is_visible=True,
            )
            prod_inv_b = CatalogProduct(
                bot_id=bot2.bot.id,
                category_id=cat2.id,
                name_vi="Key B",
                name_en="Key B",
                price_vnd=120_000,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            session.add_all([prod_inv, prod_manual, prod_inv_b])
            await session.flush()

            ids = (cat1.id, prod_inv.id, prod_manual.id, prod_inv_b.id)

        return engine, sessions, key, cipher, scope1, scope2, ids

    async def _create_order(
        self, sessions, scope: StoreScope, user_id: int, product_id: int, order_code: str
    ) -> int:
        async with sessions.begin() as session:
            await get_or_create_wallet(session, scope, user_id)
            order = Order(
                bot_id=scope.bot_id,
                order_code=order_code,
                confirmation_id=f"conf-{order_code}",
                telegram_user_id=user_id,
                product_id_snapshot=product_id,
                product_name_vi="Key Windows",
                product_name_en="Windows Key",
                fulfillment_mode="inventory",
                source_origin="own",
                quantity=1,
                unit_price_vnd=100_000,
                total_vnd=100_000,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="100000",
                payment_channel="wallet_vnd",
                locale="vi",
                status="pending",
            )
            session.add(order)
            await session.flush()
            return order.id

    async def test_bulk_import_dedupe_encryption_and_audit(self) -> None:
        _, sessions, key, cipher, scope1, _, (_, prod_inv_id, _, _) = await self._setup(
            "inv_import.db"
        )
        service = InventoryService(sessions, cipher, key)

        raw_lines = [
            "KEY-AAAA-1111",
            "   ",
            "",
            "KEY-BBBB-2222\r\n",
            "KEY-AAAA-1111",
            "KEY-CCCC-3333",
        ]
        res1 = await service.import_items(
            scope1,
            product_id=prod_inv_id,
            lines=raw_lines,
            unit_cost_vnd=40_000,
            batch_key="batch-1",
        )
        self.assertEqual(res1.product_id, prod_inv_id)
        self.assertEqual(res1.batch_key, "batch-1")
        self.assertEqual(res1.imported_count, 3)
        self.assertEqual(res1.duplicate_count, 1)
        self.assertEqual(res1.skipped_empty_count, 2)
        self.assertEqual(res1.total_available, 3)

        # Across-batch deduplication
        res2 = await service.import_items(
            scope1,
            product_id=prod_inv_id,
            lines=["KEY-BBBB-2222", "KEY-DDDD-4444"],
            unit_cost_vnd=42_000,
            batch_key="batch-2",
        )
        self.assertEqual(res2.imported_count, 1)
        self.assertEqual(res2.duplicate_count, 1)
        self.assertEqual(res2.skipped_empty_count, 0)
        self.assertEqual(res2.total_available, 4)

        # Verify encrypted at rest and never plaintext in audit or summary
        async with sessions() as session:
            rows = list(
                (
                    await session.scalars(
                        select(InventoryItem)
                        .where(
                            InventoryItem.bot_id == scope1.bot_id,
                            InventoryItem.product_id == prod_inv_id,
                        )
                        .order_by(InventoryItem.id)
                    )
                ).all()
            )
            self.assertEqual(len(rows), 4)
            for row in rows:
                self.assertNotIn("KEY-", row.payload_encrypted)
                decrypted = cipher.decrypt(row.payload_encrypted)
                self.assertTrue(decrypted.startswith("KEY-"))

            audits = list(
                (
                    await session.scalars(
                        select(StoreAuditEvent).where(StoreAuditEvent.bot_id == scope1.bot_id)
                    )
                ).all()
            )
            self.assertEqual(len(audits), 2)
            for audit in audits:
                self.assertEqual(audit.action, "inventory_imported")
                self.assertNotIn("KEY-", audit.reason_code)
                self.assertNotIn("KEY-", audit.entity_id)

            summary, total = await get_inventory_summary(session, scope1, product_id=prod_inv_id)
            self.assertEqual(total, 1)
            self.assertEqual(summary[0].available_count, 4)
            self.assertEqual(summary[0].reserved_count, 0)
            self.assertEqual(summary[0].sold_count, 0)
            self.assertEqual(len(summary[0].recent_batches), 2)
            self.assertNotIn("KEY-", repr(summary))

        # payload_hmac is deterministic and scoped by bot_id and product_id
        h1 = payload_hmac(key, 1, prod_inv_id, "KEY-AAAA-1111")
        h2 = payload_hmac(key, 1, prod_inv_id, "KEY-AAAA-1111")
        h_other_bot = payload_hmac(key, 2, prod_inv_id, "KEY-AAAA-1111")
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h_other_bot)

    async def test_import_validation_caps_and_mode_checks(self) -> None:
        (
            _,
            sessions,
            key,
            cipher,
            scope1,
            scope2,
            (_, prod_inv_id, prod_manual_id, prod_inv_b_id),
        ) = await self._setup("inv_caps.db")

        # > 500 lines
        with self.assertRaises(InventoryValidationError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_id,
                lines=[f"LINE-{i}" for i in range(MAX_IMPORT_LINES + 1)],
                unit_cost_vnd=1000,
                batch_key="too-many",
            )

        # > 4 KiB line
        with self.assertRaises(InventoryValidationError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_id,
                lines=["A" * (MAX_LINE_BYTES + 1)],
                unit_cost_vnd=1000,
                batch_key="too-long",
            )

        # Negative / bool unit_cost_vnd and blank batch_key
        with self.assertRaises(InventoryValidationError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_id,
                lines=["OK"],
                unit_cost_vnd=-1,
                batch_key="neg",
            )
        with self.assertRaises(InventoryValidationError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_id,
                lines=["OK"],
                unit_cost_vnd=True,
                batch_key="bool",
            )
        with self.assertRaises(InventoryValidationError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_id,
                lines=["OK"],
                unit_cost_vnd=100,
                batch_key="   ",
            )

        # Non-inventory mode rejected
        with self.assertRaises(InventoryModeError):
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_manual_id,
                lines=["OK"],
                unit_cost_vnd=100,
                batch_key="manual-bad",
            )

        # Cross-bot import rejected
        with self.assertRaises(Exception) as ctx:
            await import_items(
                sessions,
                cipher,
                key,
                scope1,
                product_id=prod_inv_b_id,
                lines=["OK"],
                unit_cost_vnd=100,
                batch_key="cross-bot",
            )
        self.assertEqual(getattr(ctx.exception, "code", None), "product_not_found")
        self.assertIsNotNone(scope2)

    async def test_reserve_all_or_none_sell_and_release_never_touches_sold(self) -> None:
        _, sessions, key, cipher, scope1, _, (_, prod_inv_id, _, _) = await self._setup(
            "inv_reserve.db"
        )
        await import_items(
            sessions,
            cipher,
            key,
            scope1,
            product_id=prod_inv_id,
            lines=["K1", "K2", "K3"],
            unit_cost_vnd=10_000,
            batch_key="b1",
        )
        ord1 = await self._create_order(sessions, scope1, 1001, prod_inv_id, "ORD-TEST000001")
        ord2 = await self._create_order(sessions, scope1, 1002, prod_inv_id, "ORD-TEST000002")

        # Requesting more than available raises and reserves NONE
        with self.assertRaises(InventoryInsufficientError):
            async with sessions.begin() as session:
                await reserve_items(
                    session, scope1, product_id=prod_inv_id, order_id=ord1, quantity=4
                )
        async with sessions() as session:
            self.assertEqual(await available_count(session, scope1.bot_id, prod_inv_id), 3)

        # Deterministic reserve order (lowest IDs first)
        async with sessions.begin() as session:
            ids1 = await reserve_items(
                session, scope1, product_id=prod_inv_id, order_id=ord1, quantity=2
            )
            self.assertEqual(ids1, sorted(ids1))
            sold = await mark_reserved_sold(session, scope1, order_id=ord1, now=datetime.now(UTC))
            self.assertEqual(len(sold), 2)
            self.assertTrue(all(item.status == "sold" for item in sold))

        # Releasing sold order MUST NOT touch sold items
        async with sessions.begin() as session:
            released_sold = await release_reserved_items(session, scope1, order_id=ord1)
            self.assertEqual(released_sold, 0)

        # Reserve last item for ord2 then release -> returns to available
        async with sessions.begin() as session:
            ids2 = await reserve_items(
                session, scope1, product_id=prod_inv_id, order_id=ord2, quantity=1
            )
            self.assertEqual(len(ids2), 1)
        async with sessions() as session:
            self.assertEqual(await available_count(session, scope1.bot_id, prod_inv_id), 0)

        async with sessions.begin() as session:
            released = await release_reserved_items(session, scope1, order_id=ord2)
            self.assertEqual(released, 1)
        async with sessions() as session:
            self.assertEqual(await available_count(session, scope1.bot_id, prod_inv_id), 1)

    async def test_concurrent_last_item_claim_only_one_wins(self) -> None:
        _, sessions, key, cipher, scope1, _, (_, prod_inv_id, _, _) = await self._setup(
            "inv_race.db"
        )
        await import_items(
            sessions,
            cipher,
            key,
            scope1,
            product_id=prod_inv_id,
            lines=["LAST-ONE"],
            unit_cost_vnd=10_000,
            batch_key="b-last",
        )
        ord1 = await self._create_order(sessions, scope1, 2001, prod_inv_id, "ORD-RACE000001")
        ord2 = await self._create_order(sessions, scope1, 2002, prod_inv_id, "ORD-RACE000002")

        async def _try_reserve(order_id: int) -> str:
            try:
                async with sessions.begin() as session:
                    await reserve_items(
                        session, scope1, product_id=prod_inv_id, order_id=order_id, quantity=1
                    )
                return "won"
            except InventoryInsufficientError:
                return "lost"

        results = await asyncio.gather(_try_reserve(ord1), _try_reserve(ord2))
        self.assertEqual(sorted(results), ["lost", "won"])

    async def test_storefront_inventory_count_overrides_stale_stock_and_deletes_blocked(
        self,
    ) -> None:
        (
            _,
            sessions,
            key,
            cipher,
            scope1,
            _,
            (cat1_id, prod_inv_id, prod_manual_id, _),
        ) = await self._setup("inv_catalog.db")
        repo = CatalogRepository(sessions, bot_id=1)

        # Before import, stale stock_quantity=999 MUST be overridden to 0
        prods = await repo.list_products(cat1_id, offset=0, limit=10)
        by_id = {p.id: p for p in prods}
        self.assertEqual(by_id[prod_inv_id].stock_quantity, 0)
        self.assertIsNone(by_id[prod_manual_id].stock_quantity)

        await import_items(
            sessions,
            cipher,
            key,
            scope1,
            product_id=prod_inv_id,
            lines=["X1", "X2"],
            unit_cost_vnd=5_000,
            batch_key="b-sync",
        )
        prod = await repo.get_product(prod_inv_id)
        assert prod is not None
        self.assertEqual(prod.stock_quantity, 2)

        # Delete product/category with inventory is blocked
        self.assertEqual(await repo.delete_product(prod_inv_id), ProductDeleteResult.HAS_STORE_DATA)
        self.assertEqual(await repo.delete_category(cat1_id), CategoryDeleteResult.HAS_STORE_DATA)

        # Changing fulfillment_mode while reserved is blocked
        ord1 = await self._create_order(sessions, scope1, 3001, prod_inv_id, "ORD-LOCK000001")
        async with sessions.begin() as session:
            await reserve_items(session, scope1, product_id=prod_inv_id, order_id=ord1, quantity=1)
        status, _ = await repo.save_product(
            ProductChange(
                operation=ProductOperation.EDIT,
                product_id=prod_inv_id,
                category_id=cat1_id,
                name_vi="Key Windows",
                name_en="Windows Key",
                price_vnd=100_000,
                fulfillment_mode="manual",
            )
        )
        self.assertEqual(status, ProductSaveStatus.FULFILLMENT_LOCKED)

        # Self-stocked product cannot be set to supplier mode
        status2, _ = await repo.save_product(
            ProductChange(
                operation=ProductOperation.CREATE,
                category_id=cat1_id,
                name_vi="Bad Supplier",
                name_en="Bad Supplier",
                price_vnd=10_000,
                fulfillment_mode="supplier",
            )
        )
        self.assertEqual(status2, ProductSaveStatus.INVALID_FULFILLMENT_MODE)

        # Ensure save_category works as usual
        cat_id = await repo.save_category(
            CategoryChange(operation=CategoryOperation.CREATE, name_vi="Mới", name_en="New")
        )
        self.assertIsNotNone(cat_id)

    async def test_detached_supplier_product_becomes_unconfigured_never_inventory(self) -> None:
        _, sessions, _, _, scope1, _, (cat1_id, _, _, _) = await self._setup("inv_detach.db")
        async with sessions.begin() as session:
            src = SupplierSource(
                bot_id=scope1.bot_id,
                name="Sup1",
                provider_type="canboso_v2",
                api_url="https://sup.example",
                api_key_encrypted="enc",
                status="connected",
            )
            session.add(src)
            await session.flush()
            p = CatalogProduct(
                bot_id=scope1.bot_id,
                category_id=cat1_id,
                source_id=src.id,
                external_product_id="ext-1",
                name_vi="Sup Prod",
                name_en="Sup Prod",
                price_vnd=50_000,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            session.add(p)
            await session.flush()
            pid = p.id

        # Simulate detach (source_id cleared)
        async with sessions.begin() as session:
            prod = await session.get(CatalogProduct, pid)
            assert prod is not None
            prod.source_id = None
            await session.flush()
            updated = await ensure_detached_products_unconfigured(session, scope1.bot_id)
            self.assertEqual(updated, 1)

        async with sessions() as session:
            prod = await session.get(CatalogProduct, pid)
            assert prod is not None
            self.assertEqual(prod.fulfillment_mode, "unconfigured")
