from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import StoreJob
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.store_jobs import (
    JobClaim,
    JobOutcome,
    cancel_jobs_for_ref,
    claim_jobs,
    enqueue,
    finish_job,
)
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.worker import StoreJobWorker


class StoreJobsTests(IsolatedAsyncioTestCase):
    async def _setup_two_bots(self, filename: str):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        platform = PlatformRepository(sessions)
        await platform.create_tenant_with_owner(
            name="Tenant J",
            slug="tenant-j",
            max_bots=2,
            owner_email="ownerj@example.test",
            owner_password_hash="hash",
            owner_display_name="Owner J",
        )
        _, bot2 = await platform.create_bot(
            2,
            name="Bot J",
            slug="bot-j",
            bot_token_encrypted=None,
            owner_telegram_id=None,
            status="draft",
            webhook_secret="secret-j",
        )
        assert bot2 is not None
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="system")
        scope2 = StoreScope(bot_id=bot2.bot.id, tenant_id=2, actor_kind="system")
        return sessions, scope1, scope2

    async def test_enqueue_rolls_back_with_parent_tx_and_deduplicates(self) -> None:
        sessions, scope1, _ = await self._setup_two_bots("jobs_enqueue.db")
        with self.assertRaises(RuntimeError):
            async with sessions.begin() as session:
                await enqueue(
                    session,
                    scope1,
                    kind="fulfill_order",
                    ref_id="ord-rb",
                    dedup_key="fulfill:ord-rb",
                )
                raise RuntimeError("rollback")

        async with sessions() as session:
            jobs = (await session.scalars(select(StoreJob))).all()
            self.assertEqual(len(jobs), 0)

        async with sessions.begin() as session:
            j1 = await enqueue(
                session,
                scope1,
                kind="fulfill_order",
                ref_id="ord-1",
                dedup_key="fulfill:ord-1",
            )
            j2 = await enqueue(
                session,
                scope1,
                kind="fulfill_order",
                ref_id="ord-1",
                dedup_key="fulfill:ord-1",
            )
            self.assertIsNotNone(j1)
            self.assertIsNotNone(j2)
            self.assertEqual(j1.id, j2.id)

        async with sessions() as session:
            jobs = (await session.scalars(select(StoreJob))).all()
            self.assertEqual(len(jobs), 1)

    async def test_claim_lease_expiry_and_stale_worker_cannot_finalize(self) -> None:
        sessions, scope1, _ = await self._setup_two_bots("jobs_lease.db")
        t0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        async with sessions.begin() as session:
            await enqueue(
                session,
                scope1,
                kind="notify_order",
                ref_id="ord-1",
                dedup_key="notify:ord-1",
                available_at=t0,
            )

        claims1 = await claim_jobs(sessions, now=t0, limit=5, lease_seconds=30)
        self.assertEqual(len(claims1), 1)
        c1 = claims1[0]
        self.assertEqual(c1.attempts, 1)
        self.assertEqual(c1.lease_version, 1)

        # Second claim before lease expiry returns nothing.
        claims_mid = await claim_jobs(
            sessions, now=t0 + timedelta(seconds=15), limit=5, lease_seconds=30
        )
        self.assertEqual(claims_mid, [])

        # After lease expires, another worker reclaims with incremented lease_version.
        claims2 = await claim_jobs(
            sessions, now=t0 + timedelta(seconds=31), limit=5, lease_seconds=30
        )
        self.assertEqual(len(claims2), 1)
        c2 = claims2[0]
        self.assertEqual(c2.id, c1.id)
        self.assertEqual(c2.attempts, 2)
        self.assertEqual(c2.lease_version, 2)

        # Expired worker cannot finalize.
        self.assertFalse(
            await finish_job(
                sessions,
                bot_id=c1.bot_id,
                job_id=c1.id,
                lease_version=c1.lease_version,
                outcome=JobOutcome(status="completed"),
                now=t0 + timedelta(seconds=32),
            )
        )
        # Current lease holder succeeds.
        self.assertTrue(
            await finish_job(
                sessions,
                bot_id=c2.bot_id,
                job_id=c2.id,
                lease_version=c2.lease_version,
                outcome=JobOutcome(status="completed"),
                now=t0 + timedelta(seconds=33),
            )
        )

    async def test_retry_after_backoff_and_needs_attention_dead_letter(self) -> None:
        sessions, scope1, _ = await self._setup_two_bots("jobs_retry.db")
        t0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        async with sessions.begin() as session:
            await enqueue(
                session,
                scope1,
                kind="fulfill_order",
                ref_id="ord-r",
                dedup_key="fulfill:ord-r",
                max_attempts=2,
                available_at=t0,
            )

        c1 = (await claim_jobs(sessions, now=t0, limit=5))[0]
        ok = await finish_job(
            sessions,
            bot_id=c1.bot_id,
            job_id=c1.id,
            lease_version=c1.lease_version,
            outcome=JobOutcome(status="retry", error_code="rate_limit", retry_after_seconds=45),
            now=t0,
        )
        self.assertTrue(ok)

        # Not due at +30s, due at +45s.
        self.assertEqual(await claim_jobs(sessions, now=t0 + timedelta(seconds=30)), [])
        c2 = (await claim_jobs(sessions, now=t0 + timedelta(seconds=45)))[0]
        self.assertEqual(c2.attempts, 2)

        # Reaching max_attempts moves job to needs_attention.
        ok = await finish_job(
            sessions,
            bot_id=c2.bot_id,
            job_id=c2.id,
            lease_version=c2.lease_version,
            outcome=JobOutcome(status="retry", error_code="still_failing"),
            now=t0 + timedelta(seconds=45),
        )
        self.assertTrue(ok)

        async with sessions() as session:
            job = await session.get(StoreJob, c2.id)
            assert job is not None
            self.assertEqual(job.status, "needs_attention")
            self.assertEqual(job.last_error_code, "still_failing")
            self.assertIsNone(job.leased_until)

    async def test_round_robin_and_failing_bot_isolation_in_worker(self) -> None:
        sessions, scope1, scope2 = await self._setup_two_bots("jobs_worker.db")
        t0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        async with sessions.begin() as session:
            for i in range(4):
                await enqueue(
                    session,
                    scope1,
                    kind="test_job",
                    ref_id=f"b1-{i}",
                    dedup_key=f"b1-{i}",
                    available_at=t0,
                )
            await enqueue(
                session,
                scope2,
                kind="test_job",
                ref_id="b2-0",
                dedup_key="b2-0",
                available_at=t0,
            )

        # Round-robin with limit=2 must pick one job from bot 1 AND one job from bot 2.
        claims = await claim_jobs(sessions, now=t0, limit=2)
        self.assertEqual({c.bot_id for c in claims}, {scope1.bot_id, scope2.bot_id})

        # Release claims by expiring lease and run worker where bot 1 raises.
        processed: list[tuple[int, str]] = []

        async def handler(scope: StoreScope, claim: JobClaim) -> JobOutcome:
            if scope.bot_id == scope1.bot_id:
                raise RuntimeError("bot1 secret failure")
            processed.append((scope.bot_id, claim.ref_id))
            return JobOutcome(status="completed")

        worker = StoreJobWorker(sessions, handlers={"test_job": handler}, batch_size=10)
        count = await worker.run_once(now=t0 + timedelta(seconds=120))
        self.assertEqual(count, 5)
        self.assertEqual(processed, [(scope2.bot_id, "b2-0")])

        async with sessions() as session:
            b2_job = await session.scalar(select(StoreJob).where(StoreJob.bot_id == scope2.bot_id))
            assert b2_job is not None
            self.assertEqual(b2_job.status, "completed")
            b1_jobs = (
                await session.scalars(select(StoreJob).where(StoreJob.bot_id == scope1.bot_id))
            ).all()
            self.assertTrue(all(j.status == "failed" for j in b1_jobs))
            self.assertTrue(all(j.last_error_code == "RuntimeError" for j in b1_jobs))

    async def test_cancel_jobs_for_ref(self) -> None:
        sessions, scope1, scope2 = await self._setup_two_bots("jobs_cancel.db")
        async with sessions.begin() as session:
            await enqueue(
                session,
                scope1,
                kind="fulfill_order",
                ref_id="ord-x",
                dedup_key="f:ord-x",
            )
            await enqueue(
                session,
                scope1,
                kind="notify_order",
                ref_id="ord-x",
                dedup_key="n:ord-x",
            )
            await enqueue(
                session,
                scope2,
                kind="fulfill_order",
                ref_id="ord-x",
                dedup_key="f:ord-x",
            )

        async with sessions.begin() as session:
            cancelled = await cancel_jobs_for_ref(
                session, scope1, ref_id="ord-x", kinds=["fulfill_order"]
            )
            self.assertEqual(cancelled, 1)

        async with sessions() as session:
            rows = (await session.scalars(select(StoreJob).order_by(StoreJob.id))).all()
            statuses = {(r.bot_id, r.kind): r.status for r in rows}
            self.assertEqual(statuses[(scope1.bot_id, "fulfill_order")], "cancelled")
            self.assertEqual(statuses[(scope1.bot_id, "notify_order")], "pending")
            self.assertEqual(statuses[(scope2.bot_id, "fulfill_order")], "pending")
