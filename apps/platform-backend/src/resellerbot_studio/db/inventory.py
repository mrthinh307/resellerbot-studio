import hashlib
import hmac
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import case, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import BotInstance, CatalogProduct, InventoryItem
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.wallets import WalletError, lock_bot_for_store
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import INT64_MAX, StoreScope

MAX_IMPORT_LINES = 500
MAX_LINE_BYTES = 4096
MAX_BATCH_BYTES = 2 * 1024 * 1024
_MAX_BATCH_KEY_LEN = 64
_RECENT_BATCH_LIMIT = 10


class InventoryError(Exception):
    """Base error for store inventory operations."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class InventoryModeError(InventoryError):
    """Raised when an inventory operation targets a non-inventory product."""

    def __init__(
        self, code: str = "product_not_inventory_mode", message: str | None = None
    ) -> None:
        super().__init__(code, message)


class InventoryInsufficientError(InventoryError):
    """Raised when fewer available inventory items exist than requested."""

    def __init__(self, code: str = "insufficient_inventory", message: str | None = None) -> None:
        super().__init__(code, message)


class InventoryValidationError(InventoryError):
    """Raised when an inventory import batch or parameter fails validation."""

    def __init__(self, code: str = "invalid_inventory_batch", message: str | None = None) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class ImportResult:
    product_id: int
    batch_key: str
    imported_count: int
    duplicate_count: int
    skipped_empty_count: int
    total_available: int


@dataclass(frozen=True)
class InventoryBatchSummary:
    batch_key: str
    total_count: int
    available_count: int
    reserved_count: int
    sold_count: int
    unit_cost_vnd: int
    created_at: datetime


@dataclass(frozen=True)
class InventorySummaryRow:
    product_id: int
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    available_count: int
    reserved_count: int
    sold_count: int
    recent_batches: tuple[InventoryBatchSummary, ...]


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > INT64_MAX:
        raise InventoryValidationError(message=f"{name} must be a positive integer.")
    return value


def _validate_unit_cost(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > INT64_MAX:
        raise InventoryValidationError(
            message=f"unit_cost_vnd must be an integer between 0 and {INT64_MAX}."
        )
    return value


def _validate_batch_key(value: object) -> str:
    if not isinstance(value, str):
        raise InventoryValidationError(message="batch_key must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > _MAX_BATCH_KEY_LEN:
        raise InventoryValidationError(
            message=f"batch_key must be 1..{_MAX_BATCH_KEY_LEN} non-blank characters."
        )
    return cleaned


def derive_inventory_hmac_key(encryption_key: str) -> str:
    """Derive a domain-separated HMAC subkey so services never retain the raw encryption key."""
    if not isinstance(encryption_key, str):
        raise InventoryValidationError("invalid_hmac_key", "HMAC key material must be a string.")
    cleaned = encryption_key.strip()
    if not cleaned:
        raise InventoryValidationError("invalid_hmac_key", "HMAC key material must not be empty.")
    return hmac.new(
        cleaned.encode("utf-8"),
        b"resellerbot_studio:inventory_payload_hmac:v1",
        hashlib.sha256,
    ).hexdigest()


def payload_hmac(key_material: str, bot_id: int, product_id: int, line: str) -> str:
    """Compute a deterministic HMAC-SHA256 digest scoped to (bot_id, product_id, line)."""
    if not isinstance(key_material, str) or not key_material.strip():
        raise InventoryValidationError("invalid_hmac_key", "HMAC key material must not be empty.")
    key = key_material.strip().encode("utf-8")
    message = f"{bot_id}:{product_id}:{line}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _parse_and_validate_lines(
    lines: Sequence[str], *, hmac_secret: str, bot_id: int, product_id: int
) -> tuple[list[tuple[str, str]], int, int]:
    if isinstance(lines, (str, bytes)) or not isinstance(lines, Sequence):
        raise InventoryValidationError(message="lines must be a sequence of strings.")
    if len(lines) > MAX_IMPORT_LINES:
        raise InventoryValidationError(
            "too_many_lines", f"Batch exceeds maximum of {MAX_IMPORT_LINES} lines."
        )

    candidates: list[tuple[str, str]] = []
    seen_hashes: set[str] = set()
    in_batch_duplicates = 0
    skipped_empty = 0
    total_raw_bytes = 0

    for raw in lines:
        if not isinstance(raw, str):
            raise InventoryValidationError(message="Each inventory line must be a string.")
        total_raw_bytes += len(raw.encode("utf-8"))
        if total_raw_bytes > MAX_BATCH_BYTES:
            raise InventoryValidationError(
                "batch_too_large", f"Batch exceeds maximum size of {MAX_BATCH_BYTES} bytes."
            )
        cleaned = raw.strip()
        if not cleaned:
            skipped_empty += 1
            continue
        if len(cleaned.encode("utf-8")) > MAX_LINE_BYTES:
            raise InventoryValidationError(
                "line_too_large", f"Inventory line exceeds maximum of {MAX_LINE_BYTES} bytes."
            )
        digest = payload_hmac(hmac_secret, bot_id, product_id, cleaned)
        if digest in seen_hashes:
            in_batch_duplicates += 1
            continue
        seen_hashes.add(digest)
        candidates.append((cleaned, digest))

    return candidates, in_batch_duplicates, skipped_empty


async def available_count(session: AsyncSession, bot_id: int, product_id: int) -> int:
    """Return the exact count of currently available inventory items for (bot_id, product_id)."""
    count = await session.scalar(
        select(func.count(InventoryItem.id)).where(
            InventoryItem.bot_id == bot_id,
            InventoryItem.product_id == product_id,
            InventoryItem.status == "available",
        )
    )
    return int(count or 0)


async def available_counts_by_product(
    session: AsyncSession, bot_id: int, product_ids: Sequence[int]
) -> dict[int, int]:
    """Return available inventory counts keyed by product_id for a single bot."""
    if not product_ids:
        return {}
    rows = (
        await session.execute(
            select(InventoryItem.product_id, func.count(InventoryItem.id))
            .where(
                InventoryItem.bot_id == bot_id,
                InventoryItem.product_id.in_(tuple(product_ids)),
                InventoryItem.status == "available",
            )
            .group_by(InventoryItem.product_id)
        )
    ).all()
    counts = {int(pid): 0 for pid in product_ids}
    for pid, count in rows:
        counts[int(pid)] = int(count)
    return counts


async def import_items(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    hmac_secret: str,
    scope: StoreScope,
    *,
    product_id: int,
    lines: Sequence[str],
    unit_cost_vnd: int,
    batch_key: str,
) -> ImportResult:
    """Validate, deduplicate, encrypt, and bulk-import inventory items for one product."""
    pid = _validate_positive_int(product_id, "product_id")
    cost = _validate_unit_cost(unit_cost_vnd)
    clean_batch = _validate_batch_key(batch_key)
    candidates, in_batch_duplicates, skipped_empty = _parse_and_validate_lines(
        lines, hmac_secret=hmac_secret, bot_id=scope.bot_id, product_id=pid
    )

    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise InventoryError(exc.code, str(exc)) from None

        product = await session.scalar(
            select(CatalogProduct).where(
                CatalogProduct.bot_id == scope.bot_id,
                CatalogProduct.id == pid,
            )
        )
        if product is None:
            raise InventoryError("product_not_found", "Product not found for this bot.")
        if product.fulfillment_mode != "inventory" or product.source_id is not None:
            raise InventoryModeError(
                message="Bulk inventory import requires fulfillment_mode='inventory'."
            )

        existing_hashes: set[str] = set()
        if candidates:
            all_hashes = [digest for _, digest in candidates]
            existing_hashes = set(
                (
                    await session.scalars(
                        select(InventoryItem.payload_hmac).where(
                            InventoryItem.bot_id == scope.bot_id,
                            InventoryItem.product_id == pid,
                            InventoryItem.payload_hmac.in_(all_hashes),
                        )
                    )
                ).all()
            )

        new_rows: list[InventoryItem] = []
        db_duplicates = 0
        for plaintext, digest in candidates:
            if digest in existing_hashes:
                db_duplicates += 1
                continue
            new_rows.append(
                InventoryItem(
                    bot_id=scope.bot_id,
                    product_id=pid,
                    batch_key=clean_batch,
                    payload_encrypted=cipher.encrypt(plaintext),
                    payload_hmac=digest,
                    unit_cost_vnd=cost,
                    status="available",
                    order_id=None,
                )
            )

        if new_rows:
            session.add_all(new_rows)
            await session.flush()
            await record_store_audit(
                session,
                scope,
                action="inventory_imported",
                entity_type="inventory_batch",
                entity_id=f"{pid}:{clean_batch}",
                reason_code=f"imported:{len(new_rows)}",
            )

        total_avail = await available_count(session, scope.bot_id, pid)

    return ImportResult(
        product_id=pid,
        batch_key=clean_batch,
        imported_count=len(new_rows),
        duplicate_count=in_batch_duplicates + db_duplicates,
        skipped_empty_count=skipped_empty,
        total_available=total_avail,
    )


async def reserve_items(
    session: AsyncSession,
    scope: StoreScope,
    *,
    product_id: int,
    order_id: int,
    quantity: int,
    reserved_until: datetime | None = None,
) -> list[int]:
    """Atomically reserve exactly `quantity` items in deterministic ascending ID order.

    Never commits; caller owns the transaction and must rollback on InventoryInsufficientError.
    """
    pid = _validate_positive_int(product_id, "product_id")
    oid = _validate_positive_int(order_id, "order_id")
    qty = _validate_positive_int(quantity, "quantity")
    until = _utc_now(reserved_until) if reserved_until is not None else None

    if session.bind is not None and session.bind.dialect.name == "sqlite":
        await session.execute(text("PRAGMA busy_timeout=30000"))

    candidate_ids = list(
        (
            await session.scalars(
                select(InventoryItem.id)
                .where(
                    InventoryItem.bot_id == scope.bot_id,
                    InventoryItem.product_id == pid,
                    InventoryItem.status == "available",
                )
                .order_by(InventoryItem.id.asc())
                .limit(qty)
                .with_for_update()
            )
        ).all()
    )
    if len(candidate_ids) < qty:
        raise InventoryInsufficientError(
            message=f"Requested {qty} items but only {len(candidate_ids)} available."
        )

    for item_id in candidate_ids:
        result = await session.execute(
            update(InventoryItem)
            .where(
                InventoryItem.id == item_id,
                InventoryItem.bot_id == scope.bot_id,
                InventoryItem.product_id == pid,
                InventoryItem.status == "available",
            )
            .values(status="reserved", order_id=oid, reserved_until=until)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise InventoryInsufficientError(
                message="Inventory item became unavailable concurrently."
            )

    await session.flush()
    return [int(item_id) for item_id in candidate_ids]


async def mark_reserved_sold(
    session: AsyncSession,
    scope: StoreScope,
    *,
    order_id: int,
    now: datetime | None = None,
) -> list[InventoryItem]:
    """Transition all reserved inventory items for `order_id` to `sold` (never commits)."""
    oid = _validate_positive_int(order_id, "order_id")
    sold_at = _utc_now(now)
    items = list(
        (
            await session.scalars(
                select(InventoryItem)
                .where(
                    InventoryItem.bot_id == scope.bot_id,
                    InventoryItem.order_id == oid,
                    InventoryItem.status == "reserved",
                )
                .order_by(InventoryItem.id.asc())
                .with_for_update()
            )
        ).all()
    )
    for item in items:
        item.status = "sold"
        item.sold_at = sold_at
        item.reserved_until = None
    await session.flush()
    return items


async def release_reserved_items(
    session: AsyncSession,
    scope: StoreScope,
    *,
    order_id: int,
) -> int:
    """Release reserved items for `order_id` back to `available`. Never touches `sold` items."""
    oid = _validate_positive_int(order_id, "order_id")
    result = await session.execute(
        update(InventoryItem)
        .where(
            InventoryItem.bot_id == scope.bot_id,
            InventoryItem.order_id == oid,
            InventoryItem.status == "reserved",
        )
        .values(status="available", order_id=None, reserved_until=None)
        .execution_options(synchronize_session=False)
    )
    await session.flush()
    return int(result.rowcount or 0)


async def get_inventory_summary(
    session: AsyncSession,
    scope: StoreScope,
    *,
    product_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[InventorySummaryRow], int]:
    """Return per-product inventory counts and recent batch metadata without plaintext secrets."""
    bot = await session.scalar(
        select(BotInstance).where(
            BotInstance.id == scope.bot_id,
            BotInstance.tenant_id == scope.tenant_id,
        )
    )
    if bot is None:
        raise InventoryError("bot_not_found", "Bot not found for this tenant scope.")

    safe_limit = max(1, min(100, int(limit)))
    safe_offset = max(0, int(offset))

    filters = [CatalogProduct.bot_id == scope.bot_id]
    if product_id is not None:
        filters.append(CatalogProduct.id == _validate_positive_int(product_id, "product_id"))
    else:
        has_items = (
            select(InventoryItem.id)
            .where(
                InventoryItem.bot_id == scope.bot_id,
                InventoryItem.product_id == CatalogProduct.id,
            )
            .exists()
        )
        filters.append(or_(CatalogProduct.fulfillment_mode == "inventory", has_items))

    total = int(await session.scalar(select(func.count(CatalogProduct.id)).where(*filters)) or 0)
    products = list(
        (
            await session.scalars(
                select(CatalogProduct)
                .where(*filters)
                .order_by(CatalogProduct.sort_order.asc(), CatalogProduct.id.asc())
                .limit(safe_limit)
                .offset(safe_offset)
            )
        ).all()
    )
    if not products:
        return [], total

    product_ids = [p.id for p in products]
    counts_rows = (
        await session.execute(
            select(
                InventoryItem.product_id,
                func.coalesce(func.sum(case((InventoryItem.status == "available", 1), else_=0)), 0),
                func.coalesce(func.sum(case((InventoryItem.status == "reserved", 1), else_=0)), 0),
                func.coalesce(func.sum(case((InventoryItem.status == "sold", 1), else_=0)), 0),
            )
            .where(
                InventoryItem.bot_id == scope.bot_id,
                InventoryItem.product_id.in_(product_ids),
            )
            .group_by(InventoryItem.product_id)
        )
    ).all()
    counts_by_pid = {
        int(pid): (int(avail), int(resv), int(sold)) for pid, avail, resv, sold in counts_rows
    }

    batch_rows = (
        await session.execute(
            select(
                InventoryItem.product_id,
                InventoryItem.batch_key,
                func.count(InventoryItem.id),
                func.coalesce(func.sum(case((InventoryItem.status == "available", 1), else_=0)), 0),
                func.coalesce(func.sum(case((InventoryItem.status == "reserved", 1), else_=0)), 0),
                func.coalesce(func.sum(case((InventoryItem.status == "sold", 1), else_=0)), 0),
                func.max(InventoryItem.unit_cost_vnd),
                func.max(InventoryItem.created_at),
            )
            .where(
                InventoryItem.bot_id == scope.bot_id,
                InventoryItem.product_id.in_(product_ids),
            )
            .group_by(InventoryItem.product_id, InventoryItem.batch_key)
            .order_by(func.max(InventoryItem.created_at).desc(), InventoryItem.batch_key.desc())
        )
    ).all()
    batches_by_pid: dict[int, list[InventoryBatchSummary]] = {}
    for pid, bkey, btotal, bavail, bresv, bsold, bcost, bcreated in batch_rows:
        bucket = batches_by_pid.setdefault(int(pid), [])
        if len(bucket) < _RECENT_BATCH_LIMIT:
            bucket.append(
                InventoryBatchSummary(
                    batch_key=str(bkey),
                    total_count=int(btotal),
                    available_count=int(bavail),
                    reserved_count=int(bresv),
                    sold_count=int(bsold),
                    unit_cost_vnd=int(bcost),
                    created_at=bcreated,
                )
            )

    summaries = [
        InventorySummaryRow(
            product_id=product.id,
            product_name_vi=product.name_vi,
            product_name_en=product.name_en,
            fulfillment_mode=product.fulfillment_mode,
            available_count=counts_by_pid.get(product.id, (0, 0, 0))[0],
            reserved_count=counts_by_pid.get(product.id, (0, 0, 0))[1],
            sold_count=counts_by_pid.get(product.id, (0, 0, 0))[2],
            recent_batches=tuple(batches_by_pid.get(product.id, ())),
        )
        for product in products
    ]
    return summaries, total


__all__ = [
    "MAX_BATCH_BYTES",
    "MAX_IMPORT_LINES",
    "MAX_LINE_BYTES",
    "ImportResult",
    "InventoryBatchSummary",
    "InventoryError",
    "InventoryInsufficientError",
    "InventoryModeError",
    "InventorySummaryRow",
    "InventoryValidationError",
    "available_count",
    "available_counts_by_product",
    "derive_inventory_hmac_key",
    "get_inventory_summary",
    "import_items",
    "mark_reserved_sold",
    "payload_hmac",
    "release_reserved_items",
    "reserve_items",
]
