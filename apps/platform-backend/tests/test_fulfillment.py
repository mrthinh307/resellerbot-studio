import json
from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage
from cryptography.fernet import Fernet
from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import BotContext, DatabaseBotContextLoader
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import derive_inventory_hmac_key, import_items, reserve_items
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    StoreAuditEvent,
    StoreJob,
    SupplierPurchase,
    SupplierSource,
    UserPreference,
    WalletTransaction,
)
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.store_jobs import enqueue
from resellerbot_studio.db.wallets import get_balance, get_or_create_wallet, post_entry
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.fulfillment import (
    FulfillmentConflictError,
    FulfillmentValidationError,
    complete_order,
    deliver_manual,
    fulfill_inventory_order,
    reconcile_supplier_order,
    resend_delivery,
)
from resellerbot_studio.store.notifications import (
    chunk_telegram_text,
    deliver_order_telegram,
    notify_customer_event,
    notify_owner_event,
    render_completion_html_chunks,
    render_completion_message,
)
from resellerbot_studio.store.refunds import refund_order
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers
from resellerbot_studio.suppliers.base import OrderLookupResult, PurchaseRequest, PurchaseResult

TEST_KEY = Fernet.generate_key().decode("ascii")


class _FakeTelegramSender:
    def __init__(self, fail_sequence: list[Exception | None] | None = None) -> None:
        self.sent: list[tuple[int, int, str]] = []
        self._fail_sequence = list(fail_sequence or [])

    async def send_message(
        self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
    ) -> None:
        del parse_mode
        if self._fail_sequence:
            exc = self._fail_sequence.pop(0)
            if exc is not None:
                raise exc
        self.sent.append((bot_id, chat_id, text))


class _FakeSupplierAdapter:
    supports_purchase = True

    def __init__(self, result: PurchaseResult) -> None:
        self._result = result

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        return self._result

    async def lookup_order(self, external_order_code: str) -> OrderLookupResult:
        return OrderLookupResult(found=True, order_status="pending", fulfillment_status="pending")


class FulfillmentTests(IsolatedAsyncioTestCase):
    async def _setup_env(
        self,
        filename: str,
        *,
        owner_telegram_id: int | None = 9001,
        owner_order_alerts: bool = True,
    ):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cipher = SecretCipher(TEST_KEY)

        platform = PlatformRepository(sessions)
        await platform.create_tenant_with_owner(
            name="Tenant F",
            slug="tenant-f",
            max_bots=2,
            owner_email="ownerf@example.test",
            owner_password_hash="hash",
            owner_display_name="Owner F",
        )
        async with sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            assert bot is not None
            bot.owner_telegram_id = owner_telegram_id
            bot.status = "active"
            bot.enabled_modules = ["store"]
            setting = await session.get(BotSetting, 1)
            if setting is None:
                setting = BotSetting(bot_id=1, completion_templates={})
                session.add(setting)
            setting.shop_name = "Demo Shop"
            setting.owner_order_alerts = owner_order_alerts
            setting.completion_templates = {
                "email": {
                    "vi": "Xong {order_code} tai {shop}: {product} ({email})",
                    "en": "Done {order_code} at {shop}: {product} ({email})",
                }
            }
            cat = CatalogCategory(bot_id=1, name_vi="PM", name_en="SW", is_visible=True)
            session.add(cat)
            await session.flush()
            source = SupplierSource(
                bot_id=1,
                name="Sup1",
                provider_type="canboso_v2",
                api_url="https://sup.example.test",
                api_key_encrypted=cipher.encrypt("secret-api-key-999"),
            )
            session.add(source)
            await session.flush()
            prod_manual = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Dich vu",
                name_en="Service",
                price_vnd=100_000,
                unit_cost_vnd=40_000,
                fulfillment_mode="manual",
                is_visible=True,
            )
            prod_inv = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Key",
                name_en="Key",
                price_vnd=50_000,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            prod_sup = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                source_id=source.id,
                external_product_id="ext-1",
                name_vi="Sup Prod",
                name_en="Sup Prod",
                price_vnd=80_000,
                source_price_vnd=50_000,
                fulfillment_mode="supplier",
                is_visible=True,
            )
            session.add_all([prod_manual, prod_inv, prod_sup])
            await session.flush()
            ids = (cat.id, source.id, prod_manual.id, prod_inv.id, prod_sup.id)

        scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="system")
        return sessions, cipher, scope, ids

    async def _seed_customer_order(
        self,
        sessions,
        cipher: SecretCipher,
        scope: StoreScope,
        *,
        user_id: int = 7001,
        product_id: int,
        fulfillment_mode: str,
        order_code: str = "ORD-1001",
        total_vnd: int = 100_000,
        quantity: int = 1,
        expected_cost_vnd: int | None = 40_000,
        source_id: int | None = None,
        status: str = "pending",
        needs_reconciliation: bool = False,
        answers: dict | None = None,
        locale: str = "vi",
        deposit_vnd: int = 200_000,
        supplier_status: str | None = None,
    ) -> int:
        async with sessions.begin() as session:
            await get_or_create_wallet(session, scope, user_id)
            if deposit_vnd > 0:
                await post_entry(
                    session,
                    scope,
                    user_id,
                    kind="deposit",
                    delta_vnd=deposit_vnd,
                    idempotency_key=f"seed:dep:{order_code}",
                    ref_type="seed",
                    ref_id=order_code,
                    actor_kind="system",
                )
            pref = await session.get(UserPreference, (scope.bot_id, user_id))
            if pref is None:
                session.add(
                    UserPreference(bot_id=scope.bot_id, telegram_user_id=user_id, language=locale)
                )
            order = Order(
                bot_id=scope.bot_id,
                order_code=order_code,
                confirmation_id=f"conf-{order_code}",
                telegram_user_id=user_id,
                product_id_snapshot=product_id,
                product_name_vi="San pham",
                product_name_en="Product",
                fulfillment_mode=fulfillment_mode,
                source_origin="supplier" if fulfillment_mode == "supplier" else "own",
                source_provider="canboso_v2" if fulfillment_mode == "supplier" else None,
                source_id_snapshot=source_id,
                source_id=source_id if fulfillment_mode == "supplier" else None,
                external_product_id="ext-1" if fulfillment_mode == "supplier" else None,
                quantity=quantity,
                unit_price_vnd=total_vnd // quantity,
                total_vnd=total_vnd,
                expected_cost_vnd=expected_cost_vnd,
                recovered_cost_vnd=0,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND" if locale == "vi" else "USD",
                display_amount=str(total_vnd),
                payment_channel="wallet_vnd",
                locale=locale,
                answers_encrypted=(
                    cipher.encrypt(json.dumps(answers, ensure_ascii=False))
                    if answers is not None
                    else None
                ),
                delivery_status="pending",
                status=status,
                needs_reconciliation=needs_reconciliation,
                paid_at=datetime.now(UTC),
            )
            session.add(order)
            await session.flush()
            await post_entry(
                session,
                scope,
                user_id,
                kind="purchase",
                delta_vnd=-total_vnd,
                idempotency_key=f"order:purchase:{order.id}",
                ref_type="order",
                ref_id=str(order.id),
                actor_kind="customer",
                actor_id=str(user_id),
            )
            if fulfillment_mode == "supplier" and source_id is not None:
                session.add(
                    SupplierPurchase(
                        bot_id=scope.bot_id,
                        order_id=order.id,
                        source_id=source_id,
                        provider_type="canboso_v2",
                        external_idempotency_key=f"bot1-ord{order.id}-sup",
                        source_config_version=1,
                        request_fingerprint="a" * 64,
                        status=supplier_status or "pending",
                    )
                )
            return int(order.id)

    async def test_refund_after_definitive_failure_once(self) -> None:
        sessions, cipher, scope, (_, _, prod_manual_id, _, _) = await self._setup_env(
            "refund_once.db"
        )
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
            deposit_vnd=100_000,
        )
        r1 = await refund_order(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            reason="supplier_out_of_stock",
            idempotency_key="ref-key-1",
            expected_version=1,
        )
        self.assertFalse(r1.replayed)
        self.assertEqual(r1.refunded_vnd, 100_000)

        # Replay must return replayed=True and not double-credit.
        r2 = await refund_order(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            reason="supplier_out_of_stock",
            idempotency_key="ref-key-1",
            expected_version=1,
        )
        self.assertTrue(r2.replayed)
        self.assertEqual(r1.transaction_id, r2.transaction_id)

        async with sessions() as session:
            bal = await get_balance(session, scope, 7001)
            self.assertEqual(bal, 100_000)
            order = await session.get(Order, order_id)
            assert order is not None
            self.assertEqual(order.status, "refunded")
            self.assertEqual(order.profit_vnd, 0)
            self.assertEqual(order.recovered_cost_vnd, 0)
            refund_txs = (
                await session.scalars(
                    select(WalletTransaction).where(
                        WalletTransaction.bot_id == 1,
                        WalletTransaction.kind == "refund",
                    )
                )
            ).all()
            self.assertEqual(len(refund_txs), 1)

        # Refund after completion computes unrecovered vs recovered cost.
        order_id2 = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-1002",
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
            deposit_vnd=100_000,
        )
        await complete_order(
            sessions,
            scope,
            order_id=order_id2,
            receipt_text="delivered secret",
            actual_cost_vnd=40_000,
            cipher=cipher,
        )
        r3 = await refund_order(
            sessions,
            scope,
            order_id=order_id2,
            actor_kind="admin_web",
            actor_id="1",
            reason="customer_dispute",
            idempotency_key="ref-key-2",
            recover_cost=False,
        )
        self.assertEqual(r3.recovered_cost_vnd, 0)
        async with sessions() as session:
            o2 = await session.get(Order, order_id2)
            assert o2 is not None
            self.assertEqual(o2.profit_vnd, -40_000)

        order_id3 = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-1003",
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
            deposit_vnd=100_000,
        )
        await complete_order(
            sessions,
            scope,
            order_id=order_id3,
            receipt_text="delivered secret 3",
            actual_cost_vnd=40_000,
            cipher=cipher,
        )
        r4 = await refund_order(
            sessions,
            scope,
            order_id=order_id3,
            actor_kind="admin_web",
            actor_id="1",
            reason="supplier_refunded",
            idempotency_key="ref-key-3",
            recover_cost=True,
        )
        self.assertEqual(r4.recovered_cost_vnd, 40_000)
        async with sessions() as session:
            o3 = await session.get(Order, order_id3)
            assert o3 is not None
            self.assertEqual(o3.profit_vnd, 0)

    async def test_manual_delivery_races_refund(self) -> None:
        sessions, cipher, scope, (_, _, prod_manual_id, _, prod_sup_id) = await self._setup_env(
            "manual_race.db"
        )
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
            expected_cost_vnd=35_000,
        )
        # Refund wins version 1 -> manual delivery with stale expected_version=1 must fail.
        await refund_order(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="telegram_owner",
            actor_id="9001",
            reason="cancel",
            idempotency_key="race-ref",
            expected_version=1,
        )
        with self.assertRaises(FulfillmentConflictError):
            await deliver_manual(
                sessions,
                cipher,
                scope,
                order_id=order_id,
                actor_kind="admin_web",
                actor_id="1",
                content="SECRET-MANUAL-KEY",
                idempotency_key="race-del",
                expected_version=1,
            )

        # Manual delivery rejected for blank/oversized content and non-manual orders.
        order_id2 = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-2002",
            product_id=prod_manual_id,
            fulfillment_mode="manual",
        )
        with self.assertRaises(FulfillmentValidationError):
            await deliver_manual(
                sessions,
                cipher,
                scope,
                order_id=order_id2,
                actor_kind="admin_web",
                actor_id="1",
                content="   ",
                idempotency_key="blank",
                expected_version=1,
            )
        with self.assertRaises(FulfillmentValidationError):
            await deliver_manual(
                sessions,
                cipher,
                scope,
                order_id=order_id2,
                actor_kind="admin_web",
                actor_id="1",
                content="x" * (32 * 1024 + 1),
                idempotency_key="big",
                expected_version=1,
            )
        # Duplicate click returns replayed=True.
        d1 = await deliver_manual(
            sessions,
            cipher,
            scope,
            order_id=order_id2,
            actor_kind="admin_web",
            actor_id="1",
            content="SUPER-SECRET-MANUAL",
            idempotency_key="dup-manual",
            expected_version=1,
        )
        d2 = await deliver_manual(
            sessions,
            cipher,
            scope,
            order_id=order_id2,
            actor_kind="admin_web",
            actor_id="1",
            content="SUPER-SECRET-MANUAL",
            idempotency_key="dup-manual",
            expected_version=1,
        )
        self.assertFalse(d1.replayed)
        self.assertTrue(d2.replayed)
        self.assertEqual(d1.actual_cost_vnd, 40_000)
        self.assertEqual(d1.profit_vnd, 60_000)

        # Ensure supplier order cannot be manually delivered.
        sup_order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-2003",
            product_id=prod_sup_id,
            fulfillment_mode="supplier",
            source_id=1,
        )
        with self.assertRaises(FulfillmentConflictError):
            await deliver_manual(
                sessions,
                cipher,
                scope,
                order_id=sup_order_id,
                actor_kind="admin_web",
                actor_id="1",
                content="fake",
                idempotency_key="no-manual",
                expected_version=1,
            )

        # Ensure audit log has no plaintext delivery content.
        async with sessions() as session:
            audits = (await session.scalars(select(StoreAuditEvent))).all()
            for a in audits:
                self.assertNotIn("SUPER-SECRET-MANUAL", a.reason_code)
                self.assertNotIn("SUPER-SECRET-MANUAL", a.entity_id)

    async def test_resend_preserves_item_and_balance(self) -> None:
        sessions, cipher, scope, (_, _, prod_manual_id, _, _) = await self._setup_env("resend.db")
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
            deposit_vnd=150_000,
        )
        await complete_order(
            sessions,
            scope,
            order_id=order_id,
            receipt_text="KEY-RESEND-1",
            actual_cost_vnd=40_000,
            cipher=cipher,
        )
        async with sessions() as session:
            bal_before = await get_balance(session, scope, 7001)
            tx_count_before = len((await session.scalars(select(WalletTransaction))).all())

        ok = await resend_delivery(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            idempotency_key="resend-1",
        )
        self.assertTrue(ok)
        ok_dup = await resend_delivery(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            idempotency_key="resend-1",
        )
        self.assertFalse(ok_dup)

        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, 7001), bal_before)
            tx_count_after = len((await session.scalars(select(WalletTransaction))).all())
            self.assertEqual(tx_count_after, tx_count_before)
            jobs = (
                await session.scalars(select(StoreJob).where(StoreJob.kind == "telegram_deliver"))
            ).all()
            self.assertEqual(len(jobs), 2)

        # Refund blocks resend.
        await refund_order(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            reason="refunded",
            idempotency_key="ref-after-resend",
        )
        with self.assertRaises(FulfillmentConflictError):
            await resend_delivery(
                sessions,
                scope,
                order_id=order_id,
                actor_kind="admin_web",
                actor_id="1",
                idempotency_key="resend-2",
            )

    async def test_telegram_failure_after_purchase_does_not_rebuy(self) -> None:
        sessions, cipher, scope, (_, _, prod_manual_id, _, _) = await self._setup_env("tg_fail.db")
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            total_vnd=100_000,
        )
        big_text = "\n".join(f"LINE-{i}-" + ("A" * 100) for i in range(60))
        await complete_order(
            sessions,
            scope,
            order_id=order_id,
            receipt_text=big_text,
            actual_cost_vnd=40_000,
            cipher=cipher,
        )
        chunks = chunk_telegram_text(big_text)
        self.assertGreater(len(chunks), 1)

        # First chunk succeeds, second raises RetryAfter.
        sender_retry = _FakeTelegramSender(
            [None, TelegramRetryAfter(SendMessage(chat_id=1, text="x"), "slow", 12)]
        )
        outcome1 = await deliver_order_telegram(sessions, cipher, sender_retry, scope, order_id)
        self.assertEqual(outcome1.status, "retry")
        self.assertEqual(outcome1.retry_after_seconds, 12.0)
        self.assertEqual(len(sender_retry.sent), 1)

        # Resume sends only remaining chunk(s) without duplicating part 1.
        sender_ok = _FakeTelegramSender()
        outcome2 = await deliver_order_telegram(sessions, cipher, sender_ok, scope, order_id)
        self.assertEqual(outcome2.status, "completed")
        self.assertTrue(sender_ok.sent[0][2].startswith("[2/"))

        async with sessions() as session:
            order = await session.get(Order, order_id)
            assert order is not None
            self.assertEqual(order.status, "completed")
            self.assertEqual(order.delivery_status, "sent")
            self.assertEqual(order.delivery_parts_sent, order.delivery_parts_total)

        # Permanent TelegramForbiddenError marks delivery failed while keeping order completed.
        order_id2 = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-TG-BLOCK",
            product_id=prod_manual_id,
            fulfillment_mode="manual",
        )
        await complete_order(
            sessions,
            scope,
            order_id=order_id2,
            receipt_text="SECRET-BLOCKED",
            actual_cost_vnd=10_000,
            cipher=cipher,
        )
        sender_blocked = _FakeTelegramSender(
            [TelegramForbiddenError(SendMessage(chat_id=1, text="x"), "blocked")]
        )
        outcome3 = await deliver_order_telegram(sessions, cipher, sender_blocked, scope, order_id2)
        self.assertEqual(outcome3.status, "needs_attention")
        self.assertEqual(outcome3.error_code, "telegram_forbidden")
        async with sessions() as session:
            o2 = await session.get(Order, order_id2)
            assert o2 is not None
            self.assertEqual(o2.status, "completed")
            self.assertEqual(o2.delivery_status, "failed")

    async def test_owner_alerts_do_not_leak_delivery(self) -> None:
        sessions, cipher, scope, (_, _, prod_manual_id, _, _) = await self._setup_env(
            "owner_alert.db"
        )
        secret_delivery = "TOP-SECRET-CREDENTIAL-XYZ-777"
        secret_email = "private.customer@example.test"
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_manual_id,
            fulfillment_mode="manual",
            answers={"email": secret_email},
        )
        await complete_order(
            sessions,
            scope,
            order_id=order_id,
            delivered_items=[secret_delivery],
            receipt_text=secret_delivery,
            actual_cost_vnd=20_000,
            cipher=cipher,
        )
        sender = _FakeTelegramSender()
        for kind in (
            "new",
            "manual_pending",
            "completed",
            "failed_refund",
            "reconciliation_needed",
        ):
            res = await notify_owner_event(sessions, sender, scope, f"{kind}:{order_id}")
            self.assertEqual(res.status, "completed")
        self.assertEqual(len(sender.sent), 5)
        for _, chat_id, text in sender.sent:
            self.assertEqual(chat_id, 9001)
            self.assertNotIn(secret_delivery, text)
            self.assertNotIn(secret_email, text)
            self.assertNotIn("secret-api-key-999", text)

        # Disabled owner_order_alerts skips sending cleanly.
        async with sessions.begin() as session:
            setting = await session.get(BotSetting, 1)
            assert setting is not None
            setting.owner_order_alerts = False
        sender2 = _FakeTelegramSender()
        res_off = await notify_owner_event(sessions, sender2, scope, f"completed:{order_id}")
        self.assertEqual(res_off.status, "completed")
        self.assertEqual(sender2.sent, [])

        # Missing owner_telegram_id skips sending cleanly.
        async with sessions.begin() as session:
            setting = await session.get(BotSetting, 1)
            bot = await session.get(BotInstance, 1)
            assert setting is not None and bot is not None
            setting.owner_order_alerts = True
            bot.owner_telegram_id = None
        res_no_owner = await notify_owner_event(sessions, sender2, scope, f"completed:{order_id}")
        self.assertEqual(res_no_owner.status, "completed")
        self.assertEqual(sender2.sent, [])

    async def test_completion_template_safe_substitution(self) -> None:
        rendered_vi = render_completion_message(
            templates={
                "email": {
                    "vi": "Shop={shop} Order={order_code} Prod={product} Email={email} Evil={__class__}",
                    "en": "Shop={shop} Order={order_code} Prod={product} Email={email}",
                }
            },
            locale="vi",
            shop_name="MyShop",
            order_code="ORD-99",
            product_name="{__class__} Item",
            answers={"email": "a@b.co"},
            delivered_items=["ACC:PASS"],
            receipt_text=None,
        )
        self.assertIn("Shop=MyShop", rendered_vi)
        self.assertIn("Order=ORD-99", rendered_vi)
        self.assertIn("Evil={__class__}", rendered_vi)
        self.assertIn("{__class__} Item", rendered_vi)
        self.assertIn("ACC:PASS", rendered_vi)

        rendered_en = render_completion_message(
            templates=None,
            locale="en",
            shop_name="MyShop",
            order_code="ORD-99",
            product_name="Plan",
            answers={"email": "u@example.test"},
            delivered_items=["ITEM-1"],
            receipt_text="OK",
        )
        self.assertIn("ORD-99", rendered_en)
        self.assertIn("u@example.test", rendered_en)
        self.assertIn("ITEM-1", rendered_en)
        self.assertIn("OK", rendered_en)

        long_text = "word " * 1200
        parts = chunk_telegram_text(long_text, limit=3800)
        self.assertGreater(len(parts), 1)
        for idx, part in enumerate(parts, start=1):
            self.assertLessEqual(len(part), 3800)
            self.assertTrue(part.startswith(f"[{idx}/{len(parts)}]"))

        # Single-message HTML delivery puts header, <blockquote>, and support handle together.
        single_chunks = render_completion_html_chunks(
            templates=None,
            locale="vi",
            shop_name="MyShop",
            order_code="ORD-HTML-0",
            product_name="Gói <VIP> & Pro",
            answers=None,
            delivered_items=None,
            receipt_text="user@mail.com | P@ss<1>&2",
            support_handles=("shop_admin",),
        )
        self.assertEqual(len(single_chunks), 1)
        self.assertIn("<b>✅ Đơn hàng đã hoàn tất</b>", single_chunks[0])
        self.assertIn("<code>ORD-HTML-0</code>", single_chunks[0])
        self.assertIn("Gói &lt;VIP&gt; &amp; Pro", single_chunks[0])
        self.assertIn(
            "<blockquote>📋 Thông tin bàn giao:\nuser@mail.com | P@ss&lt;1&gt;&amp;2</blockquote>",
            single_chunks[0],
        )
        self.assertIn("@shop_admin", single_chunks[0])

        # Multi-part HTML delivery keeps <blockquote> tags balanced and entities intact.
        html_chunks = render_completion_html_chunks(
            templates=None,
            locale="vi",
            shop_name="MyShop",
            order_code="ORD-HTML-1",
            product_name="Gói <VIP> & Pro",
            answers=None,
            delivered_items=None,
            receipt_text="user@mail.com | P@ss<1>&2\n" + ("line-abc-123\n" * 400),
            support_handles=("shop_admin",),
            limit=3800,
        )
        self.assertGreater(len(html_chunks), 1)
        self.assertIn("<b>✅ Đơn hàng đã hoàn tất</b>", html_chunks[0])
        self.assertTrue(any("P@ss&lt;1&gt;&amp;2" in chunk for chunk in html_chunks))
        self.assertIn("@shop_admin", html_chunks[-1])
        for chunk in html_chunks:
            self.assertLessEqual(len(chunk), 3800)
            self.assertEqual(chunk.count("<blockquote>"), chunk.count("</blockquote>"))

    async def test_reconcile_supplier_order_complete_and_reject(self) -> None:
        sessions, cipher, scope, (_, source_id, _, _, prod_sup_id) = await self._setup_env(
            "reconcile_sup.db"
        )
        # Resolution: complete
        oid_complete = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            order_code="ORD-SUP-1",
            product_id=prod_sup_id,
            fulfillment_mode="supplier",
            total_vnd=80_000,
            source_id=source_id,
            status="processing",
            needs_reconciliation=True,
            supplier_status="unknown",
        )
        rec1 = await reconcile_supplier_order(
            sessions,
            cipher,
            scope,
            order_id=oid_complete,
            actor_user_id=1,
            resolution="complete",
            evidence_code="SUP-EV-100",
            content="SUP-DELIVERED-ITEM",
            actual_cost_vnd=50_000,
            idempotency_key="rec-c-1",
            expected_version=1,
        )
        self.assertEqual(rec1.status, "completed")
        self.assertEqual(rec1.actual_cost_vnd, 50_000)
        self.assertEqual(rec1.profit_vnd, 30_000)
        async with sessions() as session:
            sp1 = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == oid_complete)
            )
            assert sp1 is not None
            self.assertEqual(sp1.status, "fulfilled")

        # Resolution: reject -> atomic refund
        oid_reject = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            user_id=7002,
            order_code="ORD-SUP-2",
            product_id=prod_sup_id,
            fulfillment_mode="supplier",
            total_vnd=80_000,
            deposit_vnd=80_000,
            source_id=source_id,
            status="processing",
            needs_reconciliation=True,
            supplier_status="unknown",
        )
        rec2 = await reconcile_supplier_order(
            sessions,
            cipher,
            scope,
            order_id=oid_reject,
            actor_user_id=1,
            resolution="reject",
            evidence_code="SUP-EV-200",
            reason="provider_confirmed_failed",
            idempotency_key="rec-r-1",
            expected_version=1,
        )
        self.assertEqual(rec2.status, "refunded")
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, 7002), 80_000)
            sp2 = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == oid_reject)
            )
            assert sp2 is not None
            self.assertEqual(sp2.status, "rejected")

    async def test_inventory_fulfillment_marks_sold_and_computes_cost(self) -> None:
        sessions, cipher, scope, (_, _, _, prod_inv_id, _) = await self._setup_env("inv_fulfill.db")
        hmac_key = derive_inventory_hmac_key(TEST_KEY)
        await import_items(
            sessions,
            cipher,
            hmac_key,
            scope,
            product_id=prod_inv_id,
            lines=["INV-KEY-AAA", "INV-KEY-BBB"],
            unit_cost_vnd=20_000,
            batch_key="batch-1",
        )
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_inv_id,
            fulfillment_mode="inventory",
            total_vnd=100_000,
            quantity=2,
            expected_cost_vnd=40_000,
        )
        async with sessions.begin() as session:
            await reserve_items(
                session, scope, product_id=prod_inv_id, order_id=order_id, quantity=2
            )

        outcome = await fulfill_inventory_order(sessions, cipher, scope, order_id)
        self.assertEqual(outcome.status, "completed")
        async with sessions() as session:
            order = await session.get(Order, order_id)
            assert order is not None
            self.assertEqual(order.status, "completed")
            self.assertEqual(order.actual_cost_vnd, 40_000)
            self.assertEqual(order.profit_vnd, 60_000)
            items = (
                await session.scalars(
                    select(InventoryItem).where(InventoryItem.order_id == order_id)
                )
            ).all()
            self.assertEqual(len(items), 2)
            self.assertTrue(all(i.status == "sold" for i in items))

        # Verify refund after completion does NOT release sold items back to available.
        await refund_order(
            sessions,
            scope,
            order_id=order_id,
            actor_kind="admin_web",
            actor_id="1",
            reason="post_delivery_refund",
            idempotency_key="inv-ref",
        )
        async with sessions() as session:
            items = (
                await session.scalars(
                    select(InventoryItem).where(InventoryItem.order_id == order_id)
                )
            ).all()
            self.assertTrue(all(i.status == "sold" for i in items))

    async def test_worker_handlers_and_bot_context_fields(self) -> None:
        sessions, cipher, scope, (_, source_id, _, _, prod_sup_id) = await self._setup_env(
            "worker_wire.db", owner_order_alerts=False
        )
        loader = DatabaseBotContextLoader(sessions, usd_to_vnd_rate=26_000)
        ctx = await loader.load_bot_context(1)
        assert ctx is not None
        self.assertFalse(ctx.owner_order_alerts)
        self.assertEqual(ctx.usd_to_vnd_rate, 26_000)
        self.assertTrue(BotContext().owner_order_alerts)
        self.assertEqual(BotContext().usd_to_vnd_rate, 25_000)

        # Wire all 6 handlers and process a supplier_purchase job end-to-end.
        order_id = await self._seed_customer_order(
            sessions,
            cipher,
            scope,
            product_id=prod_sup_id,
            fulfillment_mode="supplier",
            total_vnd=80_000,
            source_id=source_id,
        )
        async with sessions.begin() as session:
            await enqueue(
                session,
                scope,
                kind="supplier_purchase",
                ref_id=str(order_id),
                dedup_key=f"supplier_purchase:{order_id}",
            )
            session.add(
                BankEvent(
                    bot_id=1,
                    provider="sepay",
                    environment="test",
                    provider_transaction_id="tx-1",
                    payload_hash="h" * 64,
                    amount_vnd=50_000,
                    transferred_at=datetime.now(UTC),
                    status="credited",
                    matched_user_id=7001,
                )
            )
        sender = _FakeTelegramSender()
        worker = StoreJobWorker(sessions)
        register_store_job_handlers(
            worker,
            sessions,
            cipher,
            telegram_sender=sender,
            supplier_adapter_factory=lambda *_: _FakeSupplierAdapter(
                PurchaseResult(
                    status="fulfilled",
                    external_order_code="EXT-9",
                    delivered_items=("DELIV-1",),
                    actual_cost_vnd=45_000,
                )
            ),
        )
        await worker.run_once()  # supplier_purchase -> completes & enqueues telegram_deliver
        await worker.run_once()  # telegram_deliver & telegram_notify_owner

        async with sessions() as session:
            order = await session.get(Order, order_id)
            assert order is not None
            self.assertEqual(order.status, "completed")
            self.assertEqual(order.delivery_status, "sent")
            self.assertEqual(order.actual_cost_vnd, 45_000)
            self.assertEqual(order.profit_vnd, 35_000)
        self.assertEqual(len(sender.sent), 1)
        self.assertIn("DELIV-1", sender.sent[0][2])

        # Deposit notification works via notify_customer_event.
        async with sessions() as session:
            ev = await session.scalar(select(BankEvent))
            assert ev is not None
            ev_id = ev.id
        dep_outcome = await notify_customer_event(sessions, sender, scope, f"deposit:{ev_id}")
        self.assertEqual(dep_outcome.status, "completed")
        self.assertIn("50.000", sender.sent[-1][2])

        # Refund notification includes order code and product line.
        ref_outcome = await notify_customer_event(sessions, sender, scope, f"refund:{order_id}")
        self.assertEqual(ref_outcome.status, "completed")
        self.assertIn("🛍 Sản phẩm:", sender.sent[-1][2])
        self.assertIn("Hoàn tiền đơn hàng", sender.sent[-1][2])

        # Refunding a 0 VND free order succeeds without posting a zero ledger entry.
        async with sessions.begin() as session:
            await get_or_create_wallet(session, scope, 7001)
            free_order = Order(
                bot_id=scope.bot_id,
                order_code="ORD-FREE-1",
                confirmation_id="conf-free-1",
                telegram_user_id=7001,
                product_id_snapshot=1,
                product_name_vi="Quà miễn phí",
                product_name_en="Free gift",
                fulfillment_mode="manual",
                source_origin="own",
                quantity=1,
                unit_price_vnd=0,
                total_vnd=0,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="0",
                payment_channel="wallet_vnd",
                locale="vi",
                status="pending",
                delivery_status="pending",
            )
            session.add(free_order)
            await session.flush()
            free_order_id = free_order.id
        free_refund = await refund_order(
            sessions,
            scope,
            order_id=free_order_id,
            actor_kind="admin_web",
            actor_id="1",
            reason="cancelled",
            idempotency_key="ref-free-1",
        )
        self.assertEqual(free_refund.refunded_vnd, 0)
        self.assertIsNone(free_refund.transaction_id)
