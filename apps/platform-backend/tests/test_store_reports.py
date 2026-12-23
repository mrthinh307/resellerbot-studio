from datetime import UTC, date, datetime, timedelta
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotSetting,
    BotWallet,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    StoreJob,
)
from resellerbot_studio.db.store_reports import VN_TZ, operational_health, overview
from resellerbot_studio.db.wallets import get_or_create_wallet, post_entry
from resellerbot_studio.store.scope import StoreScope


class StoreReportsTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.db_url = await prepare_test_database(self, "store_reports.db")
        self.engine_cm = database_engine(self.db_url)
        self.engine = await self.engine_cm.__aenter__()
        await upgrade_database(self.engine)
        self.sessions = async_sessionmaker(self.engine)

        async with self.sessions.begin() as session:
            bot2 = BotInstance(
                tenant_id=1,
                name="Second Bot",
                slug="second-bot",
                status="active",
                enabled_modules=["store"],
            )
            session.add(bot2)
            await session.flush()
            self.bot2_id = bot2.id

            cat = CatalogCategory(bot_id=1, name_vi="Nhóm", name_en="Group", is_visible=True)
            session.add(cat)
            await session.flush()
            self.cat_id = cat.id

            prod_own = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Kho riêng",
                name_en="Own Key",
                price_vnd=100_000,
                fulfillment_mode="inventory",
                unit_cost_vnd=70_000,
                is_visible=True,
            )
            prod_sup = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Nguồn ngoài",
                name_en="Supplier Item",
                price_vnd=60_000,
                fulfillment_mode="manual",
                unit_cost_vnd=20_000,
                is_visible=True,
            )
            session.add_all([prod_own, prod_sup])
            await session.flush()
            self.prod_own_id = prod_own.id
            self.prod_sup_id = prod_sup.id

            setting = await session.get(BotSetting, 1)
            if setting is None:
                setting = BotSetting(
                    bot_id=1,
                    owner_order_alerts=True,
                    completion_templates={"email": {"vi": "ok", "en": "ok"}},
                )
                session.add(setting)
            else:
                setting.owner_order_alerts = True

        self.scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        self.scope2 = StoreScope(
            bot_id=self.bot2_id, tenant_id=1, actor_kind="admin_web", actor_id="1"
        )

    async def asyncTearDown(self) -> None:
        await self.engine_cm.__aexit__(None, None, None)

    async def _seed_order(
        self,
        *,
        bot_id: int = 1,
        user_id: int = 5001,
        code: str,
        source_origin: str = "own",
        fulfillment_mode: str = "inventory",
        product_id: int | None = None,
        total_vnd: int = 100_000,
        actual_cost_vnd: int | None = 70_000,
        recovered_cost_vnd: int = 0,
        status: str = "completed",
        was_completed: bool = True,
        needs_reconciliation: bool = False,
        created_at: datetime,
        completed_at: datetime | None = None,
        refunded_at: datetime | None = None,
    ) -> int:
        scope = StoreScope(bot_id=bot_id, tenant_id=1, actor_kind="system", actor_id="seed")
        async with self.sessions.begin() as session:
            await get_or_create_wallet(session, scope, user_id)
            order = Order(
                bot_id=bot_id,
                order_code=code,
                confirmation_id=f"conf-{code}",
                telegram_user_id=user_id,
                product_id_snapshot=product_id or self.prod_own_id,
                product_name_vi="SP",
                product_name_en="Product",
                fulfillment_mode=fulfillment_mode,
                source_origin=source_origin,
                quantity=1,
                unit_price_vnd=total_vnd,
                total_vnd=total_vnd,
                expected_cost_vnd=actual_cost_vnd,
                actual_cost_vnd=actual_cost_vnd,
                recovered_cost_vnd=recovered_cost_vnd,
                profit_vnd=(
                    (total_vnd - actual_cost_vnd)
                    if actual_cost_vnd is not None and status == "completed"
                    else None
                ),
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount=f"{total_vnd} VND",
                locale="vi",
                status=status,
                was_completed=was_completed,
                needs_reconciliation=needs_reconciliation,
                created_at=created_at,
                completed_at=completed_at,
                refunded_at=refunded_at,
            )
            session.add(order)
            await session.flush()
            return order.id

    async def test_task14_worked_example_and_deposit_excluded(self) -> None:
        # Period 1: 2026-12-01..2026-12-05 (VN time)
        p1_dt = datetime(2026, 12, 2, 10, 0, tzinfo=VN_TZ).astimezone(UTC)
        # Period 2: 2026-12-06..2026-12-10 (VN time)
        p2_dt = datetime(2026, 12, 7, 10, 0, tzinfo=VN_TZ).astimezone(UTC)

        # 500k deposit in Period 1 must NOT count as revenue or profit
        async with self.sessions.begin() as session:
            await post_entry(
                session,
                self.scope1,
                5001,
                kind="deposit",
                delta_vnd=500_000,
                idempotency_key="dep-500k",
                ref_type="topup",
                ref_id="t1",
                actor_kind="webhook",
                actor_id="sepay",
            )

        # Order A: completed 100k, cost 70k
        await self._seed_order(
            code="ORD-A",
            source_origin="own",
            total_vnd=100_000,
            actual_cost_vnd=70_000,
            created_at=p1_dt,
            completed_at=p1_dt,
        )
        # Order B: completed 60k in Period 1, cost 20k, refunded in Period 2 (no cost recovery)
        order_b_id = await self._seed_order(
            code="ORD-B",
            source_origin="supplier",
            fulfillment_mode="supplier",
            product_id=self.prod_sup_id,
            total_vnd=60_000,
            actual_cost_vnd=20_000,
            recovered_cost_vnd=0,
            status="refunded",
            was_completed=True,
            created_at=p1_dt,
            completed_at=p1_dt,
            refunded_at=p2_dt,
        )
        # Pre-delivery refund in Period 1 must NOT affect revenue or profit
        await self._seed_order(
            code="ORD-PRE",
            source_origin="own",
            total_vnd=250_000,
            actual_cost_vnd=None,
            status="refunded",
            was_completed=False,
            created_at=p1_dt,
            completed_at=None,
            refunded_at=p1_dt,
        )

        async with self.sessions() as session:
            r1 = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 5),
                source="all",
            )
            r2_no_rec = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 6),
                end_date=date(2026, 12, 10),
                source="all",
            )

        self.assertEqual(r1["gross_revenue_vnd"], 160_000)
        self.assertEqual(r1["refunded_revenue_vnd"], 0)
        self.assertEqual(r1["net_revenue_vnd"], 160_000)
        self.assertEqual(r1["actual_cost_vnd"], 90_000)
        self.assertEqual(r1["recovered_cost_vnd"], 0)
        self.assertEqual(r1["gross_profit_vnd"], 70_000)
        self.assertEqual(r1["missing_cost_orders"], 0)
        self.assertEqual(r1["orders_created_count"], 3)
        self.assertEqual(r1["refunds_in_period_count"], 1)

        self.assertEqual(r2_no_rec["gross_revenue_vnd"], 0)
        self.assertEqual(r2_no_rec["refunded_revenue_vnd"], 60_000)
        self.assertEqual(r2_no_rec["net_revenue_vnd"], -60_000)
        self.assertEqual(r2_no_rec["actual_cost_vnd"], 0)
        self.assertEqual(r2_no_rec["recovered_cost_vnd"], 0)
        self.assertEqual(r2_no_rec["gross_profit_vnd"], -60_000)
        self.assertEqual(r2_no_rec["refunds_in_period_count"], 1)

        # Now apply 20k cost recovery to Order B and check Period 2 profit = -40k
        async with self.sessions.begin() as session:
            await session.execute(
                update(Order).where(Order.id == order_b_id).values(recovered_cost_vnd=20_000)
            )
        async with self.sessions() as session:
            r2_with_rec = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 6),
                end_date=date(2026, 12, 10),
                source="all",
            )
        self.assertEqual(r2_with_rec["recovered_cost_vnd"], 20_000)
        self.assertEqual(r2_with_rec["gross_profit_vnd"], -40_000)

        # Source filter uses purchase-time source_origin snapshot
        async with self.sessions() as session:
            r1_own = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 5),
                source="own",
            )
            r1_sup = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 5),
                source="supplier",
            )
        self.assertEqual(r1_own["gross_revenue_vnd"], 100_000)
        self.assertEqual(r1_own["gross_profit_vnd"], 30_000)
        self.assertEqual(r1_sup["gross_revenue_vnd"], 60_000)
        self.assertEqual(r1_sup["gross_profit_vnd"], 40_000)

    async def test_no_fan_out_with_multiple_inventory_items(self) -> None:
        dt = datetime(2026, 12, 3, 12, 0, tzinfo=VN_TZ).astimezone(UTC)
        order_id = await self._seed_order(
            code="ORD-MULTI",
            total_vnd=300_000,
            actual_cost_vnd=150_000,
            created_at=dt,
            completed_at=dt,
        )
        async with self.sessions.begin() as session:
            for idx in range(5):
                session.add(
                    InventoryItem(
                        bot_id=1,
                        product_id=self.prod_own_id,
                        batch_key="b1",
                        payload_encrypted=f"enc-{idx}",
                        payload_hmac=f"h{idx:063d}",
                        unit_cost_vnd=30_000,
                        status="sold",
                        order_id=order_id,
                        sold_at=dt,
                    )
                )
        async with self.sessions() as session:
            report = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 3),
                end_date=date(2026, 12, 3),
            )
        self.assertEqual(report["gross_revenue_vnd"], 300_000)
        self.assertEqual(report["actual_cost_vnd"], 150_000)
        self.assertEqual(report["orders_created_count"], 1)

    async def test_vn_midnight_boundary_and_missing_cost(self) -> None:
        # 2026-12-01 16:59:59 UTC == 2026-12-01 23:59:59 VN
        before_midnight_utc = datetime(2026, 12, 1, 16, 59, 59, tzinfo=UTC)
        # 2026-12-01 17:00:00 UTC == 2026-12-02 00:00:00 VN
        at_midnight_utc = datetime(2026, 12, 1, 17, 0, 0, tzinfo=UTC)

        await self._seed_order(
            code="ORD-DAY1",
            total_vnd=50_000,
            actual_cost_vnd=None,
            created_at=before_midnight_utc,
            completed_at=before_midnight_utc,
        )
        await self._seed_order(
            code="ORD-DAY2",
            total_vnd=80_000,
            actual_cost_vnd=30_000,
            created_at=at_midnight_utc,
            completed_at=at_midnight_utc,
        )

        async with self.sessions() as session:
            report = await overview(
                session,
                self.scope1,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 2),
            )
        self.assertEqual(report["missing_cost_orders"], 1)
        self.assertEqual(report["actual_cost_vnd"], 30_000)
        self.assertEqual(report["gross_revenue_vnd"], 130_000)
        day1, day2 = report["daily"]
        self.assertEqual(day1["date"], "2026-12-01")
        self.assertEqual(day1["own_revenue_vnd"], 50_000)
        self.assertEqual(day2["date"], "2026-12-02")
        self.assertEqual(day2["own_revenue_vnd"], 80_000)

    async def test_empty_bot_returns_zeros_and_zero_filled_daily(self) -> None:
        async with self.sessions() as session:
            report = await overview(
                session,
                self.scope2,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 3),
            )
        self.assertEqual(report["gross_revenue_vnd"], 0)
        self.assertEqual(report["net_revenue_vnd"], 0)
        self.assertEqual(report["gross_profit_vnd"], 0)
        self.assertEqual(len(report["daily"]), 3)
        self.assertEqual(
            [d["date"] for d in report["daily"]],
            [
                "2026-12-01",
                "2026-12-02",
                "2026-12-03",
            ],
        )
        self.assertTrue(all(d["order_count"] == 0 for d in report["daily"]))

    async def test_invalid_date_range_raises(self) -> None:
        async with self.sessions() as session:
            with self.assertRaises(ValueError):
                await overview(
                    session,
                    self.scope1,
                    start_date=date(2026, 12, 10),
                    end_date=date(2026, 12, 1),
                )
            with self.assertRaises(ValueError):
                await overview(
                    session,
                    self.scope1,
                    start_date=date(2025, 1, 1),
                    end_date=date(2026, 1, 5),
                )

    async def test_operational_health_detects_issues_without_mutating(self) -> None:
        now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
        past = now - timedelta(minutes=15)

        # Create wallet & corrupt balance directly to simulate discrepancy
        async with self.sessions.begin() as session:
            await post_entry(
                session,
                self.scope1,
                9001,
                kind="deposit",
                delta_vnd=100_000,
                idempotency_key="h-dep-1",
                ref_type="topup",
                ref_id="ht1",
                actor_kind="webhook",
                actor_id="sepay",
            )
            await session.execute(
                update(BotWallet)
                .where(BotWallet.bot_id == 1, BotWallet.telegram_user_id == 9001)
                .values(balance_vnd=999_999)
            )
            session.add(
                StoreJob(
                    bot_id=1,
                    kind="supplier_purchase",
                    ref_id="1",
                    dedup_key="j-expired",
                    status="running",
                    leased_until=past,
                )
            )
            session.add(
                StoreJob(
                    bot_id=1,
                    kind="telegram_deliver",
                    ref_id="1",
                    dedup_key="j-attn",
                    status="needs_attention",
                )
            )
            session.add(
                BankEvent(
                    bot_id=1,
                    provider="sepay",
                    environment="test",
                    provider_transaction_id="tx-rev-1",
                    amount_vnd=50_000,
                    account_number="123456",
                    bank_code="VCB",
                    transferred_at=past,
                    payload_hash="a" * 64,
                    status="needs_review",
                    reason_code="no_code",
                )
            )

        oid = await self._seed_order(
            code="ORD-PEND",
            status="processing",
            was_completed=False,
            needs_reconciliation=True,
            created_at=past,
        )
        async with self.sessions.begin() as session:
            session.add(
                InventoryItem(
                    bot_id=1,
                    product_id=self.prod_own_id,
                    batch_key="b-exp",
                    payload_encrypted="enc",
                    payload_hmac="b" * 64,
                    unit_cost_vnd=10_000,
                    status="reserved",
                    order_id=oid,
                    reserved_until=past,
                )
            )

        async with self.sessions() as session:
            health = await operational_health(session, self.scope1, now=now)
            wallet = await session.get(BotWallet, (1, 9001))
            self.assertEqual(wallet.balance_vnd, 999_999)

        self.assertEqual(health["ledger_discrepancy_count"], 1)
        self.assertEqual(health["paid_unsettled_orders_count"], 1)
        self.assertEqual(health["needs_reconciliation_orders_count"], 1)
        self.assertEqual(health["expired_lease_jobs_count"], 1)
        self.assertEqual(health["needs_attention_jobs_count"], 1)
        self.assertEqual(health["expired_reservations_count"], 1)
        self.assertEqual(health["pending_bank_reviews_count"], 1)
        self.assertTrue(health["missing_owner_alert_target"])
