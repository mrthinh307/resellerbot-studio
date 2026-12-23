import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.db.store_jobs import JobClaim, JobOutcome, claim_jobs, finish_job
from resellerbot_studio.store.scope import StoreScope

logger = logging.getLogger(__name__)

JobHandler = Callable[[StoreScope, JobClaim], Awaitable[JobOutcome]]


class StoreJobWorker:
    """Durable DB-backed job worker with per-bot isolation and graceful shutdown."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        handlers: dict[str, JobHandler] | None = None,
        bot_id: int | None = None,
        poll_interval: float = 2.0,
        lease_seconds: int = 60,
        batch_size: int = 10,
    ) -> None:
        self._sessions = session_factory
        self._handlers: dict[str, JobHandler] = dict(handlers or {})
        self._bot_id = bot_id
        self._poll_interval = max(0.1, float(poll_interval))
        self._lease_seconds = max(1, int(lease_seconds))
        self._batch_size = max(1, int(batch_size))
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    def register_handler(self, kind: str, handler: JobHandler) -> None:
        self._handlers[kind] = handler

    async def _load_tenant_map(self, bot_ids: set[int]) -> dict[int, int]:
        if not bot_ids:
            return {}
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(BotInstance.id, BotInstance.tenant_id).where(BotInstance.id.in_(bot_ids))
                )
            ).all()
            return {int(bid): int(tid) for bid, tid in rows}

    async def run_once(self, now: datetime | None = None) -> int:
        if not self._handlers:
            return 0
        claims = await claim_jobs(
            self._sessions,
            now=now,
            limit=self._batch_size,
            lease_seconds=self._lease_seconds,
            bot_id=self._bot_id,
            kinds=tuple(self._handlers.keys()),
        )
        if not claims:
            return 0

        tenant_by_bot = await self._load_tenant_map({claim.bot_id for claim in claims})
        processed = 0
        for claim in claims:
            tenant_id = tenant_by_bot.get(claim.bot_id)
            if tenant_id is None:
                outcome = JobOutcome(status="needs_attention", error_code="bot_not_found")
            else:
                handler = self._handlers.get(claim.kind)
                if handler is None:
                    outcome = JobOutcome(status="needs_attention", error_code="missing_handler")
                else:
                    scope = StoreScope(
                        bot_id=claim.bot_id,
                        tenant_id=tenant_id,
                        actor_kind="worker",
                        actor_id=f"job:{claim.id}",
                    )
                    try:
                        outcome = await handler(scope, claim)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        outcome = JobOutcome(
                            status="retry",
                            error_code=type(exc).__name__[:64],
                        )

            try:
                finalized = await finish_job(
                    self._sessions,
                    bot_id=claim.bot_id,
                    job_id=claim.id,
                    lease_version=claim.lease_version,
                    outcome=outcome,
                    now=now,
                )
            except Exception as exc:
                logger.warning(
                    "Store job finalize failed job_id=%s bot_id=%s kind=%s error_code=%s",
                    claim.id,
                    claim.bot_id,
                    claim.kind,
                    type(exc).__name__,
                )
                continue

            if not finalized:
                logger.info(
                    "Store job lease lost job_id=%s bot_id=%s kind=%s status=%s",
                    claim.id,
                    claim.bot_id,
                    claim.kind,
                    outcome.status,
                )
            elif outcome.status != "completed":
                logger.warning(
                    "Store job job_id=%s bot_id=%s kind=%s status=%s error_code=%s",
                    claim.id,
                    claim.bot_id,
                    claim.kind,
                    outcome.status,
                    outcome.error_code or "",
                )
            processed += 1
        return processed

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        event = stop_event if stop_event is not None else asyncio.Event()
        while not event.is_set():
            try:
                processed = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Store job worker cycle failed error_code=%s", type(exc).__name__)
                processed = 0
            if processed >= self._batch_size:
                await asyncio.sleep(0)
                continue
            try:
                await asyncio.wait_for(event.wait(), timeout=self._poll_interval)
            except TimeoutError:
                continue

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(
            self.run_forever(self._stop_event), name="resellerbot-store-worker"
        )

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._stop_event = None
