import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import String, and_, cast, func, or_, select, text, union, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from resellerbot_studio.db.models import BotInstance, BotWallet, UserPreference, WalletTransaction
from resellerbot_studio.store.scope import INT64_MAX, StoreScope

LedgerKind = Literal["deposit", "purchase", "refund", "adjustment"]
_ALLOWED_KINDS: frozenset[str] = frozenset({"deposit", "purchase", "refund", "adjustment"})
_ALLOWED_ACTOR_KINDS: frozenset[str] = frozenset(
    {"customer", "admin_web", "telegram_owner", "webhook", "worker", "system"}
)
_DEPOSIT_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_DEPOSIT_CODE_LENGTH = 8
_MAX_DEPOSIT_CODE_RETRIES = 16


class WalletError(Exception):
    """Base error for store wallet operations."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class WalletConflictError(WalletError):
    """Raised on idempotency key payload mismatch, ref collision, or concurrent seq conflict."""

    def __init__(self, code: str = "idempotency_conflict", message: str | None = None) -> None:
        super().__init__(code, message)


class InsufficientBalanceError(WalletError):
    """Raised when a wallet debit would make the balance negative."""

    def __init__(self, code: str = "insufficient_balance", message: str | None = None) -> None:
        super().__init__(code, message)


class WalletValidationError(WalletError):
    """Raised on invalid ledger entry parameters."""

    def __init__(self, code: str = "invalid_wallet_entry", message: str | None = None) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class LedgerReceipt:
    transaction_id: int
    bot_id: int
    telegram_user_id: int
    seq: int
    kind: str
    delta_vnd: int
    balance_after_vnd: int
    idempotency_key: str
    ref_type: str
    ref_id: str
    replayed: bool


@dataclass(frozen=True)
class WalletSnapshot:
    bot_id: int
    telegram_user_id: int
    balance_vnd: int
    deposit_code: str
    last_entry_seq: int
    updated_at: datetime


@dataclass(frozen=True)
class CustomerWalletRow:
    bot_id: int
    telegram_user_id: int
    language: str | None
    balance_vnd: int
    deposit_code: str | None
    has_wallet: bool
    updated_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_positive_int64(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise WalletValidationError(message=f"{name} must be a positive integer.")
    if value <= 0 or value > INT64_MAX:
        raise WalletValidationError(message=f"{name} must be between 1 and {INT64_MAX}.")
    return value


def _validate_str_field(value: object, name: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise WalletValidationError(message=f"{name} must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise WalletValidationError(message=f"{name} must be 1..{max_len} non-blank characters.")
    return cleaned


def _validate_entry_inputs(
    *,
    telegram_user_id: int,
    kind: str,
    delta_vnd: int,
    idempotency_key: str,
    ref_type: str,
    ref_id: str,
    actor_kind: str,
    actor_id: str | None,
    reason: str,
) -> tuple[int, str, str, str, str | None, str]:
    uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
    if kind not in _ALLOWED_KINDS:
        raise WalletValidationError(message=f"Unsupported ledger kind: {kind!r}.")
    if isinstance(delta_vnd, bool) or not isinstance(delta_vnd, int):
        raise WalletValidationError(message="delta_vnd must be an integer.")
    if delta_vnd == 0:
        raise WalletValidationError(message="delta_vnd must be non-zero.")
    if delta_vnd < -INT64_MAX or delta_vnd > INT64_MAX:
        raise WalletValidationError(message="delta_vnd exceeds int64 bounds.")
    if kind in {"deposit", "refund"} and delta_vnd <= 0:
        raise WalletValidationError(message=f"{kind} delta_vnd must be positive.")
    if kind == "purchase" and delta_vnd >= 0:
        raise WalletValidationError(message="purchase delta_vnd must be negative.")

    clean_idem = _validate_str_field(idempotency_key, "idempotency_key", 128)
    clean_ref_type = _validate_str_field(ref_type, "ref_type", 32)
    clean_ref_id = _validate_str_field(ref_id, "ref_id", 128)
    if actor_kind not in _ALLOWED_ACTOR_KINDS:
        raise WalletValidationError(message=f"Unsupported actor_kind: {actor_kind!r}.")
    clean_actor_id: str | None = None
    if actor_id is not None:
        clean_actor_id = _validate_str_field(actor_id, "actor_id", 64)
    if not isinstance(reason, str):
        raise WalletValidationError(message="reason must be a string.")
    clean_reason = reason.strip()[:255]
    return uid, clean_idem, clean_ref_type, clean_ref_id, clean_actor_id, clean_reason


def _compute_fingerprint(
    bot_id: int,
    telegram_user_id: int,
    kind: str,
    delta_vnd: int,
    ref_type: str,
    ref_id: str,
) -> str:
    payload = json.dumps(
        [bot_id, telegram_user_id, kind, delta_vnd, ref_type, ref_id],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _receipt_from_tx(tx: WalletTransaction, *, replayed: bool) -> LedgerReceipt:
    return LedgerReceipt(
        transaction_id=tx.id,
        bot_id=tx.bot_id,
        telegram_user_id=tx.telegram_user_id,
        seq=tx.seq,
        kind=tx.kind,
        delta_vnd=tx.delta_vnd,
        balance_after_vnd=tx.balance_after_vnd,
        idempotency_key=tx.idempotency_key,
        ref_type=tx.ref_type,
        ref_id=tx.ref_id,
        replayed=replayed,
    )


def _snapshot_from_wallet(wallet: BotWallet) -> WalletSnapshot:
    return WalletSnapshot(
        bot_id=wallet.bot_id,
        telegram_user_id=wallet.telegram_user_id,
        balance_vnd=wallet.balance_vnd,
        deposit_code=wallet.deposit_code,
        last_entry_seq=wallet.last_entry_seq,
        updated_at=wallet.updated_at,
    )


async def _verify_bot_scope(session: AsyncSession, scope: StoreScope) -> BotInstance:
    bot = await session.scalar(
        select(BotInstance).where(
            BotInstance.id == scope.bot_id,
            BotInstance.tenant_id == scope.tenant_id,
        )
    )
    if bot is None:
        raise WalletError("bot_not_found", "Bot not found for this tenant scope.")
    return bot


async def lock_bot_for_store(session: AsyncSession, scope: StoreScope) -> BotInstance:
    """Verify (bot_id, tenant_id) ownership and acquire the per-bot row lock."""
    if session.bind is not None and session.bind.dialect.name == "sqlite":
        await session.execute(text("PRAGMA busy_timeout=30000"))
        await session.execute(
            update(BotInstance)
            .where(
                BotInstance.id == scope.bot_id,
                BotInstance.tenant_id == scope.tenant_id,
            )
            .values(status=BotInstance.status)
        )
    bot = await session.scalar(
        select(BotInstance)
        .where(
            BotInstance.id == scope.bot_id,
            BotInstance.tenant_id == scope.tenant_id,
        )
        .with_for_update()
    )
    if bot is None:
        raise WalletError("bot_not_found", "Bot not found for this tenant scope.")
    return bot


def generate_deposit_code() -> str:
    """Generate an 8-char uppercase alphanumeric deposit code without ambiguous characters."""
    return "".join(secrets.choice(_DEPOSIT_CODE_ALPHABET) for _ in range(_DEPOSIT_CODE_LENGTH))


async def _select_wallet(
    session: AsyncSession, bot_id: int, telegram_user_id: int, *, for_update: bool = False
) -> BotWallet | None:
    stmt = select(BotWallet).where(
        BotWallet.bot_id == bot_id,
        BotWallet.telegram_user_id == telegram_user_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def get_or_create_wallet(
    session: AsyncSession, scope: StoreScope, telegram_user_id: int
) -> BotWallet:
    """Lazily create a per-bot wallet inside the caller's transaction (never commits)."""
    uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
    await lock_bot_for_store(session, scope)
    existing = await _select_wallet(session, scope.bot_id, uid, for_update=True)
    if existing is not None:
        return existing

    for _ in range(_MAX_DEPOSIT_CODE_RETRIES):
        code = generate_deposit_code()
        try:
            async with session.begin_nested():
                wallet = BotWallet(
                    bot_id=scope.bot_id,
                    telegram_user_id=uid,
                    balance_vnd=0,
                    deposit_code=code,
                    last_entry_seq=0,
                )
                session.add(wallet)
                await session.flush()
            return await _select_wallet(session, scope.bot_id, uid, for_update=True) or wallet
        except IntegrityError:
            concurrent = await _select_wallet(session, scope.bot_id, uid, for_update=True)
            if concurrent is not None:
                return concurrent
    raise WalletConflictError("deposit_code_exhausted", "Could not allocate a unique deposit code.")


async def post_entry(
    session: AsyncSession,
    scope: StoreScope,
    telegram_user_id: int,
    *,
    kind: LedgerKind,
    delta_vnd: int,
    idempotency_key: str,
    ref_type: str,
    ref_id: str,
    actor_kind: str,
    actor_id: str | None = None,
    reason: str = "",
) -> LedgerReceipt:
    """Append an immutable wallet ledger entry and update balance atomically (never commits)."""
    uid, clean_idem, clean_ref_type, clean_ref_id, clean_actor_id, clean_reason = (
        _validate_entry_inputs(
            telegram_user_id=telegram_user_id,
            kind=kind,
            delta_vnd=delta_vnd,
            idempotency_key=idempotency_key,
            ref_type=ref_type,
            ref_id=ref_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            reason=reason,
        )
    )
    fingerprint = _compute_fingerprint(
        scope.bot_id, uid, kind, delta_vnd, clean_ref_type, clean_ref_id
    )

    # Lock ordering: bot scope -> idempotency check -> business ref check -> wallet row -> update.
    await lock_bot_for_store(session, scope)

    existing_idem = await session.scalar(
        select(WalletTransaction).where(
            WalletTransaction.bot_id == scope.bot_id,
            WalletTransaction.idempotency_key == clean_idem,
        )
    )
    if existing_idem is not None:
        if existing_idem.request_fingerprint == fingerprint:
            return _receipt_from_tx(existing_idem, replayed=True)
        raise WalletConflictError(
            "idempotency_conflict",
            "Idempotency key was already used with a different ledger request.",
        )

    existing_ref = await session.scalar(
        select(WalletTransaction).where(
            WalletTransaction.bot_id == scope.bot_id,
            WalletTransaction.kind == kind,
            WalletTransaction.ref_type == clean_ref_type,
            WalletTransaction.ref_id == clean_ref_id,
        )
    )
    if existing_ref is not None:
        if existing_ref.request_fingerprint == fingerprint:
            return _receipt_from_tx(existing_ref, replayed=True)
        raise WalletConflictError(
            "idempotency_conflict",
            "Business reference was already posted with a different ledger request.",
        )

    wallet = await get_or_create_wallet(session, scope, uid)
    new_balance = wallet.balance_vnd + delta_vnd
    if new_balance < 0:
        raise InsufficientBalanceError()
    if new_balance > INT64_MAX:
        raise WalletValidationError(message="Resulting balance exceeds int64 bounds.")

    prev_seq = wallet.last_entry_seq
    next_seq = prev_seq + 1
    now = _utc_now()

    result = await session.execute(
        update(BotWallet)
        .where(
            BotWallet.bot_id == scope.bot_id,
            BotWallet.telegram_user_id == uid,
            BotWallet.last_entry_seq == prev_seq,
            BotWallet.balance_vnd + delta_vnd >= 0,
        )
        .values(
            balance_vnd=BotWallet.balance_vnd + delta_vnd,
            last_entry_seq=next_seq,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise WalletConflictError("wallet_conflict", "Wallet state changed concurrently.")

    session.expire(wallet)

    tx = WalletTransaction(
        bot_id=scope.bot_id,
        telegram_user_id=uid,
        seq=next_seq,
        kind=kind,
        delta_vnd=delta_vnd,
        balance_after_vnd=new_balance,
        idempotency_key=clean_idem,
        request_fingerprint=fingerprint,
        ref_type=clean_ref_type,
        ref_id=clean_ref_id,
        actor_kind=actor_kind,
        actor_id=clean_actor_id,
        reason=clean_reason,
    )
    session.add(tx)
    await session.flush()
    return _receipt_from_tx(tx, replayed=False)


async def get_balance(session: AsyncSession, scope: StoreScope, telegram_user_id: int) -> int:
    """Return wallet balance in VND (0 when wallet does not exist yet; never creates it)."""
    uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
    await _verify_bot_scope(session, scope)
    balance = await session.scalar(
        select(BotWallet.balance_vnd).where(
            BotWallet.bot_id == scope.bot_id,
            BotWallet.telegram_user_id == uid,
        )
    )
    return int(balance) if balance is not None else 0


async def get_wallet(
    session: AsyncSession, scope: StoreScope, telegram_user_id: int
) -> WalletSnapshot | None:
    """Return wallet snapshot or None without creating a row."""
    uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
    await _verify_bot_scope(session, scope)
    wallet = await _select_wallet(session, scope.bot_id, uid)
    return _snapshot_from_wallet(wallet) if wallet is not None else None


async def list_entries(
    session: AsyncSession,
    scope: StoreScope,
    telegram_user_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[WalletTransaction], int]:
    """List immutable ledger transactions for one customer wallet, newest first."""
    uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
    await _verify_bot_scope(session, scope)
    safe_limit = max(1, min(100, int(limit)))
    safe_offset = max(0, int(offset))
    filters = (
        WalletTransaction.bot_id == scope.bot_id,
        WalletTransaction.telegram_user_id == uid,
    )
    total = int(await session.scalar(select(func.count(WalletTransaction.id)).where(*filters)) or 0)
    rows = list(
        (
            await session.scalars(
                select(WalletTransaction)
                .where(*filters)
                .order_by(WalletTransaction.seq.desc(), WalletTransaction.id.desc())
                .limit(safe_limit)
                .offset(safe_offset)
            )
        ).all()
    )
    return rows, total


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_customers_with_wallets(
    session: AsyncSession,
    scope: StoreScope,
    *,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[CustomerWalletRow], int]:
    """List all known bot customers (user_preferences UNION bot_wallets) with wallet summary."""
    await _verify_bot_scope(session, scope)
    safe_limit = max(1, min(100, int(limit)))
    safe_offset = max(0, int(offset))

    pref_ids = select(UserPreference.telegram_user_id.label("telegram_user_id")).where(
        UserPreference.bot_id == scope.bot_id
    )
    wallet_ids = select(BotWallet.telegram_user_id.label("telegram_user_id")).where(
        BotWallet.bot_id == scope.bot_id
    )
    all_ids = union(pref_ids, wallet_ids).subquery("customer_ids")

    base = (
        select(
            all_ids.c.telegram_user_id,
            UserPreference.language,
            BotWallet.balance_vnd,
            BotWallet.deposit_code,
            BotWallet.updated_at.label("wallet_updated_at"),
            UserPreference.updated_at.label("pref_updated_at"),
        )
        .outerjoin(
            UserPreference,
            and_(
                UserPreference.bot_id == scope.bot_id,
                UserPreference.telegram_user_id == all_ids.c.telegram_user_id,
            ),
        )
        .outerjoin(
            BotWallet,
            and_(
                BotWallet.bot_id == scope.bot_id,
                BotWallet.telegram_user_id == all_ids.c.telegram_user_id,
            ),
        )
    )

    if search is not None and search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        base = base.where(
            or_(
                cast(all_ids.c.telegram_user_id, String).ilike(pattern, escape="\\"),
                func.coalesce(BotWallet.deposit_code, "").ilike(pattern, escape="\\"),
            )
        )

    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = (
        await session.execute(
            base.order_by(
                func.coalesce(BotWallet.updated_at, UserPreference.updated_at).desc(),
                all_ids.c.telegram_user_id.desc(),
            )
            .limit(safe_limit)
            .offset(safe_offset)
        )
    ).all()

    items = [
        CustomerWalletRow(
            bot_id=scope.bot_id,
            telegram_user_id=int(uid),
            language=language,
            balance_vnd=int(balance_vnd) if balance_vnd is not None else 0,
            deposit_code=deposit_code,
            has_wallet=deposit_code is not None,
            updated_at=wallet_updated_at if wallet_updated_at is not None else pref_updated_at,
        )
        for uid, language, balance_vnd, deposit_code, wallet_updated_at, pref_updated_at in rows
    ]
    return items, total


async def reconcile_wallet_ledger(
    session: AsyncSession,
    scope: StoreScope,
    telegram_user_id: int | None = None,
) -> list[dict[str, object]]:
    """Read-only detector for wallet balance, sequence, or running-chain mismatches."""
    await _verify_bot_scope(session, scope)
    stmt = select(BotWallet).where(BotWallet.bot_id == scope.bot_id)
    if telegram_user_id is not None:
        uid = _validate_positive_int64(telegram_user_id, "telegram_user_id")
        stmt = stmt.where(BotWallet.telegram_user_id == uid)
    wallets = list((await session.scalars(stmt.order_by(BotWallet.telegram_user_id))).all())

    mismatches: list[dict[str, object]] = []
    for wallet in wallets:
        txs = list(
            (
                await session.scalars(
                    select(WalletTransaction)
                    .where(
                        WalletTransaction.bot_id == scope.bot_id,
                        WalletTransaction.telegram_user_id == wallet.telegram_user_id,
                    )
                    .order_by(WalletTransaction.seq.asc(), WalletTransaction.id.asc())
                )
            ).all()
        )
        issues: list[str] = []
        running_balance = 0
        expected_seq = 1
        last_seq = 0
        for tx in txs:
            if tx.seq != expected_seq:
                issues.append(f"seq_gap:{expected_seq}->{tx.seq}")
            running_balance += tx.delta_vnd
            if tx.balance_after_vnd != running_balance:
                issues.append(
                    f"balance_chain_mismatch:seq={tx.seq}"
                    f":expected={running_balance}:actual={tx.balance_after_vnd}"
                )
            last_seq = tx.seq
            expected_seq = tx.seq + 1

        if wallet.balance_vnd != running_balance:
            issues.append("balance_sum_mismatch")
        if wallet.last_entry_seq != last_seq:
            issues.append("last_seq_mismatch")

        if issues:
            mismatches.append(
                {
                    "bot_id": scope.bot_id,
                    "telegram_user_id": wallet.telegram_user_id,
                    "wallet_balance_vnd": wallet.balance_vnd,
                    "ledger_sum_vnd": running_balance,
                    "wallet_last_entry_seq": wallet.last_entry_seq,
                    "ledger_last_seq": last_seq,
                    "issues": issues,
                }
            )
    return mismatches


__all__ = [
    "INT64_MAX",
    "CustomerWalletRow",
    "InsufficientBalanceError",
    "LedgerKind",
    "LedgerReceipt",
    "WalletConflictError",
    "WalletError",
    "WalletSnapshot",
    "WalletValidationError",
    "generate_deposit_code",
    "get_balance",
    "get_or_create_wallet",
    "get_wallet",
    "list_customers_with_wallets",
    "list_entries",
    "lock_bot_for_store",
    "post_entry",
    "reconcile_wallet_ledger",
]
