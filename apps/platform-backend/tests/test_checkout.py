from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.checkout import (
    CheckoutError,
    answer_requirement,
    cancel_checkout,
    confirm_wallet_purchase,
    generate_order_code,
    set_prompt_message_id,
    set_quantity,
    start_checkout,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import available_count, import_items
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BotInstance,
    CatalogCategory,
    CatalogProduct,
    CheckoutSession,
    Order,
    StoreAuditEvent,
    StoreJob,
    SupplierPurchase,
    SupplierSource,
)
from resellerbot_studio.db.orders import get_customer_order, list_customer_orders
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.wallets import get_balance, post_entry
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.checkout import CheckoutService
from resellerbot_studio.store.orders import CustomerOrderService
from resellerbot_studio.store.scope import StoreScope


class CheckoutTests(IsolatedAsyncioTestCase):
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
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="customer", actor_id="1001")
        scope2 = StoreScope(bot_id=bot2.bot.id, tenant_id=2, actor_kind="customer", actor_id="1001")

        async with sessions.begin() as session:
            bot1 = await session.get(BotInstance, 1)
            assert bot1 is not None
            bot1.status = "active"
            bot1.enabled_modules = ["store"]
            bot2_row = await session.get(BotInstance, bot2.bot.id)
            assert bot2_row is not None
            bot2_row.enabled_modules = ["store"]

            cat = CatalogCategory(bot_id=1, name_vi="Cửa hàng", name_en="Store", is_visible=True)
            session.add(cat)
            await session.flush()

            src_canboso = SupplierSource(
                bot_id=1,
                name="Canboso",
                provider_type="canboso_v2",
                api_url="https://canboso.example",
                api_key_encrypted=cipher.encrypt("secret-api-key"),
                status="connected",
            )
            src_internal = SupplierSource(
                bot_id=1,
                name="Internal",
                provider_type="internal_source_v1",
                api_url="https://internal.example",
                api_key_encrypted=cipher.encrypt("secret-internal-key"),
                status="connected",
            )
            session.add_all([src_canboso, src_internal])
            await session.flush()

            p_sup = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=src_canboso.id,
                external_product_id="ext-slot-1",
                external_product_type="slot",
                purchase_requirements={"quantityFixed": 1},
                name_vi="Slot GPT",
                name_en="GPT Slot",
                price_vnd=100_000,
                source_price_vnd=70_000,
                stock_quantity=5,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            p_internal = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=src_internal.id,
                external_product_id="ext-int-1",
                name_vi="Internal Item",
                name_en="Internal Item",
                price_vnd=50_000,
                source_price_vnd=30_000,
                stock_quantity=10,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            p_inv = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Key Office",
                name_en="Office Key",
                price_vnd=80_000,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            p_manual = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Gói thủ công",
                name_en="Manual Plan",
                price_vnd=60_000,
                unit_cost_vnd=20_000,
                stock_quantity=None,
                fulfillment_mode="manual",
                is_visible=True,
            )
            p_unconf = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Chưa cấu hình",
                name_en="Unconfigured",
                price_vnd=40_000,
                fulfillment_mode="unconfigured",
                is_visible=True,
            )
            p_detached = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=None,
                external_product_id="old-ext",
                name_vi="Detached Sup",
                name_en="Detached Sup",
                price_vnd=40_000,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            p_bad_req = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=src_canboso.id,
                external_product_id="ext-bad-req",
                purchase_requirements={"fields": ["password"]},
                name_vi="Bad Req",
                name_en="Bad Req",
                price_vnd=40_000,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            session.add_all([p_sup, p_internal, p_inv, p_manual, p_unconf, p_detached, p_bad_req])
            await session.flush()

            prods = {
                "supplier": p_sup.id,
                "internal": p_internal.id,
                "inventory": p_inv.id,
                "manual": p_manual.id,
                "unconfigured": p_unconf.id,
                "detached": p_detached.id,
                "bad_req": p_bad_req.id,
            }

        return sessions, key, cipher, scope1, scope2, prods

    async def _fund(self, sessions, scope: StoreScope, user_id: int, amount_vnd: int) -> None:
        async with sessions.begin() as session:
            await post_entry(
                session,
                scope,
                user_id,
                kind="deposit",
                delta_vnd=amount_vnd,
                idempotency_key=f"seed-{scope.bot_id}-{user_id}-{amount_vnd}",
                ref_type="topup",
                ref_id=f"seed-{user_id}-{amount_vnd}",
                actor_kind="webhook",
                actor_id="sepay",
                reason="seed balance",
            )

    def test_generate_order_code_format(self) -> None:
        for _ in range(100):
            code = generate_order_code()
            self.assertTrue(code.startswith("ORD-"))
            suffix = code[4:]
            self.assertEqual(len(suffix), 10)
            for ch in ("0", "O", "1", "I"):
                self.assertNotIn(ch, suffix)

    async def test_supplier_full_flow_idempotent_confirm_and_single_draft(self) -> None:
        sessions, _, cipher, scope1, _, prods = await self._setup("co_supplier.db")
        await self._fund(sessions, scope1, 1001, 100_000)
        now = datetime.now(UTC)

        service = CheckoutService(sessions, cipher)
        draft1 = await service.start_checkout(
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["supplier"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        # Starting a second draft expires the first
        draft2 = await service.start_checkout(
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["supplier"],
            language="en",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        self.assertNotEqual(draft1.confirmation_id, draft2.confirmation_id)
        async with sessions() as session:
            old_row = await session.scalar(
                select(CheckoutSession).where(
                    CheckoutSession.bot_id == scope1.bot_id,
                    CheckoutSession.confirmation_id == draft1.confirmation_id,
                )
            )
            assert old_row is not None
            self.assertEqual(old_row.status, "expired")

        self.assertEqual(draft2.payment_channel, "wallet_vnd")
        self.assertEqual(draft2.step, "requirements")
        self.assertEqual(draft2.quantity_fixed, 1)
        self.assertEqual(draft2.display_currency, "USD")
        self.assertEqual(draft2.display_amount, "4.00")

        updated_msg = await set_prompt_message_id(
            sessions, scope1, 1001, draft2.confirmation_id, 555
        )
        self.assertTrue(updated_msg)

        # Fixed quantity cannot be changed to 2
        with self.assertRaises(CheckoutError) as ctx:
            await set_quantity(
                sessions,
                scope1,
                1001,
                confirmation_id=draft2.confirmation_id,
                quantity=2,
                quote_version=draft2.quote_version,
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "invalid_quantity")

        # Answer email requirement -> encrypted in DB, step moves to confirm
        draft3 = await answer_requirement(
            sessions,
            cipher,
            scope1,
            1001,
            confirmation_id=draft2.confirmation_id,
            field_key="customer_email",
            value="Alice@Example.COM",
            quote_version=draft2.quote_version,
            now=now,
        )
        self.assertEqual(draft3.step, "confirm")
        self.assertEqual(draft3.quote_version, draft2.quote_version + 1)

        # Confirm purchases atomically
        receipt1 = await confirm_wallet_purchase(
            sessions,
            cipher,
            scope1,
            1001,
            confirmation_id=draft2.confirmation_id,
            usd_to_vnd_rate=25_000,
            now=now,
        )
        self.assertFalse(receipt1.replayed)
        self.assertEqual(receipt1.payment_channel, "wallet_vnd")
        self.assertEqual(receipt1.total_vnd, 100_000)
        self.assertEqual(receipt1.source_origin, "supplier")
        self.assertEqual(receipt1.balance_after_vnd, 0)

        # Confirm TWICE even with balance now 0 and session consumed/expired -> returns same order!
        receipt2 = await confirm_wallet_purchase(
            sessions,
            cipher,
            scope1,
            1001,
            confirmation_id=draft2.confirmation_id,
            usd_to_vnd_rate=25_000,
            now=now + timedelta(hours=5),
        )
        self.assertTrue(receipt2.replayed)
        self.assertEqual(receipt2.order_id, receipt1.order_id)
        self.assertEqual(receipt2.order_code, receipt1.order_code)

        # Verify wallet, SupplierPurchase, jobs, audit
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope1, 1001), 0)
            order = await session.get(Order, receipt1.order_id)
            assert order is not None
            self.assertEqual(order.expected_cost_vnd, 70_000)
            self.assertNotIn("alice@example.com", (order.answers_encrypted or "").lower())

            sp = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == order.id)
            )
            assert sp is not None
            self.assertEqual(sp.status, "pending")
            self.assertEqual(sp.external_idempotency_key, f"bot1-ord{order.id}-sup")

            jobs = list(
                (
                    await session.scalars(select(StoreJob).where(StoreJob.bot_id == scope1.bot_id))
                ).all()
            )
            kinds = {j.kind for j in jobs}
            self.assertEqual(kinds, {"supplier_purchase", "telegram_notify_owner"})

            audits = list(
                (
                    await session.scalars(
                        select(StoreAuditEvent).where(StoreAuditEvent.action == "order_created")
                    )
                ).all()
            )
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0].delta_vnd, -100_000)

    async def test_inventory_purchase_and_rollback_on_insufficient_stock(self) -> None:
        sessions, key, cipher, scope1, _, prods = await self._setup("co_inventory.db")
        await self._fund(sessions, scope1, 1001, 500_000)
        await import_items(
            sessions,
            cipher,
            key,
            scope1,
            product_id=prods["inventory"],
            lines=["OFF-1", "OFF-2"],
            unit_cost_vnd=25_000,
            batch_key="off-b1",
        )
        now = datetime.now(UTC)

        draft = await start_checkout(
            sessions,
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["inventory"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        draft = await set_quantity(
            sessions,
            scope1,
            1001,
            confirmation_id=draft.confirmation_id,
            quantity=2,
            quote_version=draft.quote_version,
            usd_to_vnd_rate=25_000,
            now=now,
        )
        self.assertEqual(draft.total_vnd, 160_000)

        # Simulate another buyer taking 1 item before confirm -> MUST rollback debit completely!
        await import_items(
            sessions,
            cipher,
            key,
            scope1,
            product_id=prods["inventory"],
            lines=["OFF-3"],
            unit_cost_vnd=30_000,
            batch_key="off-b2",
        )
        # First buyer purchases 2 items -> expected cost = 25k + 25k = 50k
        receipt = await confirm_wallet_purchase(
            sessions,
            cipher,
            scope1,
            1001,
            confirmation_id=draft.confirmation_id,
            usd_to_vnd_rate=25_000,
            now=now,
        )
        self.assertEqual(receipt.source_origin, "own")
        self.assertEqual(receipt.total_vnd, 160_000)

        async with sessions() as session:
            order = await session.get(Order, receipt.order_id)
            assert order is not None
            self.assertEqual(order.expected_cost_vnd, 50_000)
            self.assertEqual(await available_count(session, scope1.bot_id, prods["inventory"]), 1)
            self.assertEqual(await get_balance(session, scope1, 1001), 340_000)

        # Now start checkout for 1 item, then consume it via another session before confirming
        d_race = await start_checkout(
            sessions,
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["inventory"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        d_winner = await start_checkout(
            sessions,
            scope1,
            1002,
            chat_id=1002,
            product_id=prods["inventory"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        await self._fund(sessions, scope1, 1002, 100_000)
        await confirm_wallet_purchase(
            sessions,
            cipher,
            scope1,
            1002,
            confirmation_id=d_winner.confirmation_id,
            usd_to_vnd_rate=25_000,
            now=now,
        )
        # d_race must fail pre-commit and NOT debit user 1001
        with self.assertRaises(CheckoutError) as ctx:
            await confirm_wallet_purchase(
                sessions,
                cipher,
                scope1,
                1001,
                confirmation_id=d_race.confirmation_id,
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "insufficient_inventory")
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope1, 1001), 340_000)

    async def test_manual_purchase_and_customer_order_views_hide_internals(self) -> None:
        sessions, _, cipher, scope1, scope2, prods = await self._setup("co_manual.db")
        await self._fund(sessions, scope1, 1001, 200_000)
        now = datetime.now(UTC)

        draft = await start_checkout(
            sessions,
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["manual"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        receipt = await confirm_wallet_purchase(
            sessions,
            cipher,
            scope1,
            1001,
            confirmation_id=draft.confirmation_id,
            usd_to_vnd_rate=25_000,
            now=now,
        )
        self.assertEqual(receipt.source_origin, "own")
        self.assertEqual(receipt.payment_channel, "wallet_vnd")

        async with sessions() as session:
            order = await session.get(Order, receipt.order_id)
            assert order is not None
            self.assertEqual(order.expected_cost_vnd, 20_000)
            jobs = list(
                (
                    await session.scalars(select(StoreJob).where(StoreJob.bot_id == scope1.bot_id))
                ).all()
            )
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].kind, "telegram_notify_owner")
            self.assertTrue(jobs[0].ref_id.startswith("manual_pending:"))

        # Customer order views hide cost/profit/source_id/external_product_id/secrets
        orders, total = await list_customer_orders(sessions, scope1, 1001)
        self.assertEqual(total, 1)
        view = orders[0]
        for forbidden in (
            "expected_cost_vnd",
            "actual_cost_vnd",
            "profit_vnd",
            "source_id",
            "external_product_id",
            "answers_encrypted",
            "delivery_encrypted",
        ):
            self.assertFalse(hasattr(view, forbidden))

        # Delivery decrypted ONLY for owning (bot_id, user_id) when completed
        svc = CustomerOrderService(sessions, cipher)
        detail_pending = await svc.get_order(scope1, 1001, receipt.order_code)
        assert detail_pending is not None
        self.assertIsNone(detail_pending.delivery_text)

        async with sessions.begin() as session:
            order = await session.get(Order, receipt.order_id)
            assert order is not None
            order.status = "completed"
            order.delivery_encrypted = cipher.encrypt("SECRET-DELIVERY-LINE")
            order.completed_at = now

        detail_done = await get_customer_order(sessions, cipher, scope1, 1001, receipt.order_code)
        assert detail_done is not None
        self.assertEqual(detail_done.delivery_text, "SECRET-DELIVERY-LINE")

        # Foreign user or foreign bot cannot view
        self.assertIsNone(
            await get_customer_order(sessions, cipher, scope1, 9999, receipt.order_code)
        )
        self.assertIsNone(
            await get_customer_order(sessions, cipher, scope2, 1001, receipt.order_code)
        )

    async def test_blocked_pre_charge_cases(self) -> None:
        sessions, _, cipher, scope1, _, prods = await self._setup("co_blocks.db")
        await self._fund(sessions, scope1, 1001, 500_000)
        now = datetime.now(UTC)

        # unconfigured
        with self.assertRaises(CheckoutError) as ctx:
            await start_checkout(
                sessions,
                scope1,
                1001,
                chat_id=1001,
                product_id=prods["unconfigured"],
                language="vi",
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "product_unconfigured")

        # detached supplier product
        with self.assertRaises(CheckoutError) as ctx:
            await start_checkout(
                sessions,
                scope1,
                1001,
                chat_id=1001,
                product_id=prods["detached"],
                language="vi",
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "product_unconfigured")

        # internal_source_v1 unsupported purchase
        with self.assertRaises(CheckoutError) as ctx:
            await start_checkout(
                sessions,
                scope1,
                1001,
                chat_id=1001,
                product_id=prods["internal"],
                language="vi",
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "supplier_purchase_unsupported")

        # unsupported/sensitive requirement schema
        with self.assertRaises(CheckoutError) as ctx:
            await start_checkout(
                sessions,
                scope1,
                1001,
                chat_id=1001,
                product_id=prods["bad_req"],
                language="vi",
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "unsupported_purchase_requirements")

        # expired session
        draft_exp = await start_checkout(
            sessions,
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["manual"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        with self.assertRaises(CheckoutError) as ctx:
            await confirm_wallet_purchase(
                sessions,
                cipher,
                scope1,
                1001,
                confirmation_id=draft_exp.confirmation_id,
                usd_to_vnd_rate=25_000,
                now=now + timedelta(seconds=601),
            )
        self.assertEqual(ctx.exception.code, "session_expired")

        # foreign user
        with self.assertRaises(CheckoutError) as ctx:
            await confirm_wallet_purchase(
                sessions,
                cipher,
                scope1,
                9999,
                confirmation_id=draft_exp.confirmation_id,
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "session_not_found")

        # repriced product blocks confirm
        draft_reprice = await start_checkout(
            sessions,
            scope1,
            1001,
            chat_id=1001,
            product_id=prods["manual"],
            language="vi",
            usd_to_vnd_rate=25_000,
            now=now,
        )
        async with sessions.begin() as session:
            p = await session.get(CatalogProduct, prods["manual"])
            assert p is not None
            p.price_vnd = 99_000
        with self.assertRaises(CheckoutError) as ctx:
            await confirm_wallet_purchase(
                sessions,
                cipher,
                scope1,
                1001,
                confirmation_id=draft_reprice.confirmation_id,
                usd_to_vnd_rate=25_000,
                now=now,
            )
        self.assertEqual(ctx.exception.code, "price_changed")

        # cancel checkout
        cancelled = await cancel_checkout(sessions, scope1, 1001, draft_reprice.confirmation_id)
        self.assertTrue(cancelled)
        cancelled_again = await cancel_checkout(
            sessions, scope1, 1001, draft_reprice.confirmation_id
        )
        self.assertFalse(cancelled_again)

        # No balance deducted at all!
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope1, 1001), 500_000)
