import asyncio
from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.store_jobs import claim_jobs, enqueue
from resellerbot_studio.db.wallets import (
    InsufficientBalanceError,
    get_balance,
    get_or_create_wallet,
    post_entry,
    reconcile_wallet_ledger,
)
from resellerbot_studio.store.scope import StoreScope


class StoreConcurrencyTests(IsolatedAsyncioTestCase):
    async def _two_session_factories(self, filename: str):
        url = await prepare_test_database(self, filename)
        cm1 = database_engine(url)
        cm2 = database_engine(url)
        e1 = await cm1.__aenter__()
        e2 = await cm2.__aenter__()
        self.addAsyncCleanup(cm1.__aexit__, None, None, None)
        self.addAsyncCleanup(cm2.__aexit__, None, None, None)
        await upgrade_database(e1)
        s1 = async_sessionmaker(e1, expire_on_commit=False)
        s2 = async_sessionmaker(e2, expire_on_commit=False)
        scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="customer", actor_id="999")
        return s1, s2, scope

    async def test_concurrent_debits_prevent_double_spend(self) -> None:
        s1, s2, scope = await self._two_session_factories("conc_debit.db")
        async with s1.begin() as session:
            await post_entry(
                session,
                scope,
                999,
                kind="deposit",
                delta_vnd=100_000,
                idempotency_key="seed",
                ref_type="topup",
                ref_id="seed",
                actor_kind="webhook",
            )

        async def debit(sessions, key: str, ref: str):
            async with sessions.begin() as session:
                return await post_entry(
                    session,
                    scope,
                    999,
                    kind="purchase",
                    delta_vnd=-80_000,
                    idempotency_key=key,
                    ref_type="order",
                    ref_id=ref,
                    actor_kind="customer",
                    actor_id="999",
                )

        results = await asyncio.gather(
            debit(s1, "debit-a", "ord-a"),
            debit(s2, "debit-b", "ord-b"),
            return_exceptions=True,
        )
        successes = [r for r in results if not isinstance(r, BaseException)]
        failures = [r for r in results if isinstance(r, InsufficientBalanceError)]
        self.assertEqual(len(successes), 1, f"Unexpected results: {results!r}")
        self.assertEqual(len(failures), 1, f"Unexpected results: {results!r}")

        async with s1() as session:
            self.assertEqual(await get_balance(session, scope, 999), 20_000)
            self.assertEqual(await reconcile_wallet_ledger(session, scope), [])

    async def test_concurrent_first_time_wallet_creation(self) -> None:
        s1, s2, scope = await self._two_session_factories("conc_create.db")

        async def create(sessions):
            async with sessions.begin() as session:
                w = await get_or_create_wallet(session, scope, 888)
                return w.deposit_code

        codes = await asyncio.gather(create(s1), create(s2))
        self.assertEqual(codes[0], codes[1])

    async def test_concurrent_same_idempotency_key_returns_same_tx(self) -> None:
        s1, s2, scope = await self._two_session_factories("conc_idem.db")
        async with s1.begin() as session:
            await post_entry(
                session,
                scope,
                777,
                kind="deposit",
                delta_vnd=100_000,
                idempotency_key="seed-777",
                ref_type="topup",
                ref_id="seed-777",
                actor_kind="webhook",
            )

        async def purchase(sessions):
            async with sessions.begin() as session:
                return await post_entry(
                    session,
                    scope,
                    777,
                    kind="purchase",
                    delta_vnd=-80_000,
                    idempotency_key="same-key",
                    ref_type="order",
                    ref_id="same-order",
                    actor_kind="customer",
                )

        r1, r2 = await asyncio.gather(purchase(s1), purchase(s2))
        self.assertEqual(r1.transaction_id, r2.transaction_id)
        self.assertNotEqual(r1.replayed, r2.replayed)

        async with s1() as session:
            self.assertEqual(await get_balance(session, scope, 777), 20_000)
            self.assertEqual(await reconcile_wallet_ledger(session, scope), [])

    async def test_concurrent_job_claims_only_one_worker_wins(self) -> None:
        s1, s2, scope = await self._two_session_factories("conc_jobs.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        async with s1.begin() as session:
            await enqueue(
                session,
                scope,
                kind="fulfill_order",
                ref_id="ord-c1",
                dedup_key="fulfill:ord-c1",
                available_at=now,
            )

        c1, c2 = await asyncio.gather(
            claim_jobs(s1, now=now, limit=5),
            claim_jobs(s2, now=now, limit=5),
        )
        all_claims = [*c1, *c2]
        self.assertEqual(len(all_claims), 1)
