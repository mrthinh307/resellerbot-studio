from datetime import datetime
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import UserPreference
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.store_audit import list_store_audit, record_store_audit
from resellerbot_studio.db.wallets import (
    INT64_MAX,
    InsufficientBalanceError,
    WalletConflictError,
    WalletError,
    WalletValidationError,
    generate_deposit_code,
    get_balance,
    get_or_create_wallet,
    get_wallet,
    list_customers_with_wallets,
    list_entries,
    post_entry,
    reconcile_wallet_ledger,
)
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.wallet import WalletService


class WalletLedgerTests(IsolatedAsyncioTestCase):
    async def _setup_two_bots(self, filename: str):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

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
            status="draft",
            webhook_secret="secret-b",
        )
        assert bot2 is not None
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        scope2 = StoreScope(bot_id=bot2.bot.id, tenant_id=2, actor_kind="admin_web", actor_id="2")
        return engine, sessions, scope1, scope2

    async def test_generate_deposit_code_excludes_ambiguous_chars(self) -> None:
        for _ in range(100):
            code = generate_deposit_code()
            self.assertEqual(len(code), 8)
            self.assertTrue(code.isupper() or code.isalnum())
            for ch in ("0", "O", "1", "I"):
                self.assertNotIn(ch, code)

    async def test_lazy_creation_and_deposit_purchase_refund_adjustment(self) -> None:
        _, sessions, scope1, _ = await self._setup_two_bots("wallet_lifecycle.db")
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope1, 1001), 0)
            self.assertIsNone(await get_wallet(session, scope1, 1001))

        async with sessions.begin() as session:
            wallet = await get_or_create_wallet(session, scope1, 1001)
            self.assertEqual(wallet.balance_vnd, 0)
            self.assertEqual(len(wallet.deposit_code), 8)
            first_code = wallet.deposit_code

            same_wallet = await get_or_create_wallet(session, scope1, 1001)
            self.assertEqual(same_wallet.deposit_code, first_code)

        async with sessions.begin() as session:
            dep = await post_entry(
                session,
                scope1,
                1001,
                kind="deposit",
                delta_vnd=100_000,
                idempotency_key="dep-1",
                ref_type="topup",
                ref_id="t1",
                actor_kind="webhook",
                actor_id="sepay",
                reason="bank topup",
            )
            self.assertEqual(dep.seq, 1)
            self.assertEqual(dep.balance_after_vnd, 100_000)
            self.assertFalse(dep.replayed)

            pur = await post_entry(
                session,
                scope1,
                1001,
                kind="purchase",
                delta_vnd=-60_000,
                idempotency_key="pur-1",
                ref_type="order",
                ref_id="o1",
                actor_kind="customer",
                actor_id="1001",
            )
            self.assertEqual(pur.seq, 2)
            self.assertEqual(pur.balance_after_vnd, 40_000)

            ref = await post_entry(
                session,
                scope1,
                1001,
                kind="refund",
                delta_vnd=60_000,
                idempotency_key="ref-1",
                ref_type="order",
                ref_id="o1",
                actor_kind="system",
            )
            self.assertEqual(ref.seq, 3)
            self.assertEqual(ref.balance_after_vnd, 100_000)

            adj = await post_entry(
                session,
                scope1,
                1001,
                kind="adjustment",
                delta_vnd=-25_000,
                idempotency_key="adj-1",
                ref_type="admin_adjustment",
                ref_id="a1",
                actor_kind="admin_web",
                actor_id="1",
                reason="correction",
            )
            self.assertEqual(adj.seq, 4)
            self.assertEqual(adj.balance_after_vnd, 75_000)

        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope1, 1001), 75_000)
            entries, total = await list_entries(session, scope1, 1001, limit=2, offset=0)
            self.assertEqual(total, 4)
            self.assertEqual([e.seq for e in entries], [4, 3])
            self.assertEqual(await reconcile_wallet_ledger(session, scope1), [])

    async def test_idempotency_checked_before_insufficient_balance_and_conflicts(self) -> None:
        _, sessions, scope1, _ = await self._setup_two_bots("wallet_idem.db")
        async with sessions.begin() as session:
            await post_entry(
                session,
                scope1,
                2002,
                kind="deposit",
                delta_vnd=100_000,
                idempotency_key="dep-2",
                ref_type="topup",
                ref_id="t2",
                actor_kind="webhook",
            )
            first = await post_entry(
                session,
                scope1,
                2002,
                kind="purchase",
                delta_vnd=-80_000,
                idempotency_key="pur-2",
                ref_type="order",
                ref_id="o2",
                actor_kind="customer",
            )
            self.assertEqual(first.balance_after_vnd, 20_000)

        # Balance is now 20_000, but replaying pur-2 (-80_000) must return replayed receipt, NOT InsufficientBalanceError.
        async with sessions.begin() as session:
            replay = await post_entry(
                session,
                scope1,
                2002,
                kind="purchase",
                delta_vnd=-80_000,
                idempotency_key="pur-2",
                ref_type="order",
                ref_id="o2",
                actor_kind="customer",
            )
            self.assertTrue(replay.replayed)
            self.assertEqual(replay.transaction_id, first.transaction_id)
            self.assertEqual(replay.balance_after_vnd, 20_000)

        # Same idempotency_key with different payload raises WalletConflictError.
        with self.assertRaises(WalletConflictError):
            async with sessions.begin() as session:
                await post_entry(
                    session,
                    scope1,
                    2002,
                    kind="purchase",
                    delta_vnd=-70_000,
                    idempotency_key="pur-2",
                    ref_type="order",
                    ref_id="o2",
                    actor_kind="customer",
                )

        # Same business ref (bot_id, kind, ref_type, ref_id) with different delta raises WalletConflictError.
        with self.assertRaises(WalletConflictError):
            async with sessions.begin() as session:
                await post_entry(
                    session,
                    scope1,
                    2002,
                    kind="purchase",
                    delta_vnd=-10_000,
                    idempotency_key="pur-2-alt",
                    ref_type="order",
                    ref_id="o2",
                    actor_kind="customer",
                )

        # Different idempotency_key & ref with insufficient balance raises InsufficientBalanceError.
        with self.assertRaises(InsufficientBalanceError):
            async with sessions.begin() as session:
                await post_entry(
                    session,
                    scope1,
                    2002,
                    kind="purchase",
                    delta_vnd=-30_000,
                    idempotency_key="pur-3",
                    ref_type="order",
                    ref_id="o3",
                    actor_kind="customer",
                )

    async def test_validation_rejects_wrong_sign_bool_zero_and_overflow(self) -> None:
        _, sessions, scope1, _ = await self._setup_two_bots("wallet_validation.db")
        cases = [
            ("deposit", -100),
            ("deposit", 0),
            ("refund", -100),
            ("purchase", 100),
            ("purchase", 0),
            ("adjustment", 0),
            ("deposit", True),
            ("purchase", False),
            ("deposit", INT64_MAX + 1),
        ]
        for idx, (kind, delta) in enumerate(cases):
            with self.subTest(kind=kind, delta=delta):
                with self.assertRaises(WalletValidationError):
                    async with sessions.begin() as session:
                        await post_entry(
                            session,
                            scope1,
                            3003,
                            kind=kind,  # type: ignore[arg-type]
                            delta_vnd=delta,  # type: ignore[arg-type]
                            idempotency_key=f"bad-{idx}",
                            ref_type="test",
                            ref_id=str(idx),
                            actor_kind="system",
                        )

        async with sessions.begin() as session:
            await post_entry(
                session,
                scope1,
                3003,
                kind="deposit",
                delta_vnd=INT64_MAX,
                idempotency_key="max-dep",
                ref_type="topup",
                ref_id="max",
                actor_kind="system",
            )
        with self.assertRaises(WalletValidationError):
            async with sessions.begin() as session:
                await post_entry(
                    session,
                    scope1,
                    3003,
                    kind="deposit",
                    delta_vnd=1,
                    idempotency_key="overflow-dep",
                    ref_type="topup",
                    ref_id="overflow",
                    actor_kind="system",
                )

    async def test_rollback_preserves_consistency(self) -> None:
        _, sessions, scope1, _ = await self._setup_two_bots("wallet_rollback.db")
        with self.assertRaises(RuntimeError):
            async with sessions.begin() as session:
                await post_entry(
                    session,
                    scope1,
                    4004,
                    kind="deposit",
                    delta_vnd=50_000,
                    idempotency_key="rb-1",
                    ref_type="topup",
                    ref_id="rb",
                    actor_kind="webhook",
                )
                await record_store_audit(
                    session,
                    scope1,
                    action="wallet_credited",
                    entity_type="wallet",
                    entity_id="4004",
                    reason_code="topup",
                    delta_vnd=50_000,
                )
                raise RuntimeError("boom")

        async with sessions() as session:
            self.assertIsNone(await get_wallet(session, scope1, 4004))
            self.assertEqual(await list_store_audit(session, scope1.bot_id), [])

    async def test_list_customers_reconcile_mismatch_and_cross_bot_isolation(self) -> None:
        engine, sessions, scope1, scope2 = await self._setup_two_bots("wallet_iso.db")
        async with sessions.begin() as session:
            # Customer 5001 has user_preferences only (no wallet yet).
            session.add(UserPreference(bot_id=scope1.bot_id, telegram_user_id=5001, language="vi"))
            # Customer 5002 has wallet only (no user_preferences).
            await post_entry(
                session,
                scope1,
                5002,
                kind="deposit",
                delta_vnd=25_000,
                idempotency_key="b1-dep",
                ref_type="topup",
                ref_id="b1",
                actor_kind="webhook",
            )
            # Customer 5001 on bot 2 with separate wallet & balance.
            await post_entry(
                session,
                scope2,
                5001,
                kind="deposit",
                delta_vnd=90_000,
                idempotency_key="b2-dep",
                ref_type="topup",
                ref_id="b2",
                actor_kind="webhook",
            )

        async with sessions() as session:
            rows1, total1 = await list_customers_with_wallets(session, scope1)
            self.assertEqual(total1, 2)
            by_id = {row.telegram_user_id: row for row in rows1}
            self.assertFalse(by_id[5001].has_wallet)
            self.assertEqual(by_id[5001].balance_vnd, 0)
            self.assertIsNone(by_id[5001].deposit_code)
            self.assertEqual(by_id[5001].language, "vi")
            self.assertTrue(by_id[5002].has_wallet)
            self.assertEqual(by_id[5002].balance_vnd, 25_000)
            self.assertIsNotNone(by_id[5002].deposit_code)

            # Bot 2 wallet is isolated.
            self.assertEqual(await get_balance(session, scope1, 5001), 0)
            self.assertEqual(await get_balance(session, scope2, 5001), 90_000)

        # Wrong tenant ownership rejected.
        wrong_scope = StoreScope(
            bot_id=scope1.bot_id, tenant_id=scope2.tenant_id, actor_kind="admin_web"
        )
        with self.assertRaises(WalletError):
            async with sessions.begin() as session:
                await get_or_create_wallet(session, wrong_scope, 5001)

        # Synthetic mismatch detected by read-only reconcile_wallet_ledger.
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE bot_wallets SET balance_vnd = 99999 "
                    "WHERE bot_id = :bid AND telegram_user_id = 5002"
                ),
                {"bid": scope1.bot_id},
            )
        async with sessions() as session:
            mismatches = await reconcile_wallet_ledger(session, scope1)
            self.assertEqual(len(mismatches), 1)
            self.assertEqual(mismatches[0]["telegram_user_id"], 5002)
            self.assertEqual(mismatches[0]["wallet_balance_vnd"], 99_999)
            self.assertEqual(mismatches[0]["ledger_sum_vnd"], 25_000)
            # Read-only: balance remains untouched.
            self.assertEqual(await get_balance(session, scope1, 5002), 99_999)

    async def test_wallet_service_adjust_requires_reason_and_audits_once(self) -> None:
        _, sessions, scope1, _ = await self._setup_two_bots("wallet_service.db")
        service = WalletService(sessions)
        with self.assertRaises(WalletValidationError):
            await service.adjust_balance(
                scope1,
                6001,
                delta_vnd=10_000,
                idempotency_key="svc-adj-bad",
                reason="   ",
            )

        r1 = await service.adjust_balance(
            scope1,
            6001,
            delta_vnd=50_000,
            idempotency_key="svc-adj-1",
            reason="promo credit",
        )
        r2 = await service.adjust_balance(
            scope1,
            6001,
            delta_vnd=50_000,
            idempotency_key="svc-adj-1",
            reason="promo credit",
        )
        self.assertFalse(r1.replayed)
        self.assertTrue(r2.replayed)
        self.assertEqual(await service.get_balance(scope1, 6001), 50_000)

        async with sessions() as session:
            audits = await list_store_audit(
                session, scope1.bot_id, entity_type="wallet", entity_id="6001"
            )
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0].delta_vnd, 50_000)
            self.assertIsInstance(audits[0].created_at, datetime)
