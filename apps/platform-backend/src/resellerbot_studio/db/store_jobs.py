from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import StoreJob
from resellerbot_studio.store.scope import StoreScope

JobStatus = Literal["completed", "retry", "failed", "cancelled", "needs_attention"]


@dataclass(frozen=True)
class JobClaim:
    id: int
    bot_id: int
    kind: str
    ref_id: str
    dedup_key: str
    attempts: int
    max_attempts: int
    lease_version: int


@dataclass(frozen=True)
class JobOutcome:
    status: JobStatus
    error_code: str | None = None
    retry_after_seconds: float | None = None


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def enqueue(
    session: AsyncSession,
    scope: StoreScope,
    *,
    kind: str,
    ref_id: str,
    dedup_key: str,
    max_attempts: int = 5,
    available_at: datetime | None = None,
) -> StoreJob | None:
    """Enqueue an idempotent job inside the caller's transaction (never commits)."""
    clean_kind = kind.strip()[:32]
    clean_ref = str(ref_id).strip()[:128]
    clean_dedup = dedup_key.strip()[:128]
    if not clean_kind or not clean_ref or not clean_dedup:
        raise ValueError("kind, ref_id, and dedup_key must be non-blank.")
    safe_max = max(1, int(max_attempts))
    when = _utc_now(available_at)

    existing = await session.scalar(
        select(StoreJob).where(
            StoreJob.bot_id == scope.bot_id,
            StoreJob.dedup_key == clean_dedup,
        )
    )
    if existing is not None:
        return existing

    try:
        async with session.begin_nested():
            job = StoreJob(
                bot_id=scope.bot_id,
                kind=clean_kind,
                ref_id=clean_ref,
                dedup_key=clean_dedup,
                status="pending",
                attempts=0,
                max_attempts=safe_max,
                available_at=when,
                lease_version=0,
            )
            session.add(job)
            await session.flush()
        return job
    except IntegrityError:
        return await session.scalar(
            select(StoreJob).where(
                StoreJob.bot_id == scope.bot_id,
                StoreJob.dedup_key == clean_dedup,
            )
        )


def _round_robin_interleave(jobs: Sequence[StoreJob]) -> list[StoreJob]:
    buckets: dict[int, deque[StoreJob]] = defaultdict(deque)
    for job in jobs:
        buckets[job.bot_id].append(job)
    ordered: list[StoreJob] = []
    bot_ids = sorted(buckets)
    while True:
        added = False
        for bid in bot_ids:
            bucket = buckets[bid]
            if bucket:
                ordered.append(bucket.popleft())
                added = True
        if not added:
            break
    return ordered


def _due_condition(now: datetime):
    return or_(
        and_(StoreJob.status.in_(("pending", "failed")), StoreJob.available_at <= now),
        and_(StoreJob.status == "running", StoreJob.leased_until < now),
    )


async def claim_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    limit: int = 10,
    lease_seconds: int = 60,
    bot_id: int | None = None,
    kinds: Sequence[str] | None = None,
) -> list[JobClaim]:
    """Atomically claim due jobs using conditional lease updates and per-bot round-robin."""
    safe_limit = max(1, int(limit))
    if kinds is not None and len(kinds) == 0:
        return []
    current_time = _utc_now(now)
    leased_until = current_time + timedelta(seconds=max(1, int(lease_seconds)))

    base_filters = [_due_condition(current_time)]
    if bot_id is not None:
        base_filters.append(StoreJob.bot_id == bot_id)
    if kinds is not None:
        base_filters.append(StoreJob.kind.in_(tuple(kinds)))

    # Fetch a slightly wider window so round-robin stays fair even if one bot has a backlog.
    candidate_limit = max(safe_limit * 10, 100)
    async with session_factory() as session:
        candidates = list(
            (
                await session.scalars(
                    select(StoreJob)
                    .where(*base_filters)
                    .order_by(StoreJob.available_at.asc(), StoreJob.id.asc())
                    .limit(candidate_limit)
                )
            ).all()
        )
    if not candidates:
        return []

    ordered = _round_robin_interleave(candidates)
    claims: list[JobClaim] = []
    async with session_factory.begin() as session:
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            await session.execute(text("PRAGMA busy_timeout=30000"))
        for candidate in ordered:
            if len(claims) >= safe_limit:
                break
            old_ver = candidate.lease_version
            new_ver = old_ver + 1
            new_attempts = candidate.attempts + 1
            result = await session.execute(
                update(StoreJob)
                .where(
                    StoreJob.id == candidate.id,
                    StoreJob.bot_id == candidate.bot_id,
                    StoreJob.lease_version == old_ver,
                    _due_condition(current_time),
                )
                .values(
                    status="running",
                    attempts=new_attempts,
                    lease_version=new_ver,
                    leased_until=leased_until,
                    updated_at=current_time,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 1:
                claims.append(
                    JobClaim(
                        id=candidate.id,
                        bot_id=candidate.bot_id,
                        kind=candidate.kind,
                        ref_id=candidate.ref_id,
                        dedup_key=candidate.dedup_key,
                        attempts=new_attempts,
                        max_attempts=candidate.max_attempts,
                        lease_version=new_ver,
                    )
                )
    return claims


def _backoff_seconds(attempts: int, retry_after_seconds: float | None) -> float:
    if retry_after_seconds is not None:
        return max(0.0, float(retry_after_seconds))
    return min(3600.0, float(2 ** min(max(1, attempts), 10)))


async def finish_job(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    bot_id: int,
    job_id: int,
    lease_version: int,
    outcome: JobOutcome,
    now: datetime | None = None,
) -> bool:
    """Finalize a running job only if bot_id, id, status=='running', and lease_version match."""
    current_time = _utc_now(now)
    error_code = outcome.error_code[:64] if outcome.error_code else None

    async with session_factory.begin() as session:
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            await session.execute(text("PRAGMA busy_timeout=30000"))
        row = await session.scalar(
            select(StoreJob).where(
                StoreJob.id == job_id,
                StoreJob.bot_id == bot_id,
                StoreJob.status == "running",
                StoreJob.lease_version == lease_version,
            )
        )
        if row is None:
            return False

        values: dict[str, object] = {
            "leased_until": None,
            "last_error_code": error_code,
            "updated_at": current_time,
        }
        if outcome.status in {"completed", "cancelled", "needs_attention"}:
            values["status"] = outcome.status
        else:
            if row.attempts >= row.max_attempts:
                values["status"] = "needs_attention"
            else:
                values["status"] = "failed"
                delay = _backoff_seconds(row.attempts, outcome.retry_after_seconds)
                values["available_at"] = current_time + timedelta(seconds=delay)

        result = await session.execute(
            update(StoreJob)
            .where(
                StoreJob.id == job_id,
                StoreJob.bot_id == bot_id,
                StoreJob.status == "running",
                StoreJob.lease_version == lease_version,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1


async def cancel_jobs_for_ref(
    session: AsyncSession,
    scope: StoreScope,
    *,
    ref_id: str,
    kinds: Sequence[str] | None = None,
) -> int:
    """Cancel pending or failed jobs matching (bot_id, ref_id[, kinds]) inside caller's tx."""
    if kinds is not None and len(kinds) == 0:
        return 0
    filters = [
        StoreJob.bot_id == scope.bot_id,
        StoreJob.ref_id == str(ref_id),
        StoreJob.status.in_(("pending", "failed")),
    ]
    if kinds is not None:
        filters.append(StoreJob.kind.in_(tuple(kinds)))
    result = await session.execute(
        update(StoreJob)
        .where(*filters)
        .values(status="cancelled", leased_until=None, updated_at=_utc_now())
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


__all__ = [
    "JobClaim",
    "JobOutcome",
    "JobStatus",
    "cancel_jobs_for_ref",
    "claim_jobs",
    "enqueue",
    "finish_job",
]
