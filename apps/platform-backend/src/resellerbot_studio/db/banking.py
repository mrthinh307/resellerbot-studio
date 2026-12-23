from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from resellerbot_studio.db.models import BankEvent, BotBankSetting, BotInstance, WalletTopup
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.wallets import WalletError, lock_bot_for_store
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import INT64_MAX, StoreScope

_ALLOWED_ENVIRONMENTS: frozenset[str] = frozenset({"test", "live"})
_ALLOWED_EVENT_STATUSES: frozenset[str] = frozenset(
    {"credited", "needs_review", "rejected", "anomaly"}
)


class BankingError(Exception):
    """Base error for per-bot bank settings, topups, and bank events."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class BankSettingsConflictError(BankingError):
    """Raised on stale settings version or blocked account reassignment."""

    def __init__(self, code: str = "bank_settings_conflict", message: str | None = None) -> None:
        super().__init__(code, message)


class BankAccountInUseError(BankingError):
    """Raised when (environment, normalized_account) is already assigned to another bot."""

    def __init__(self, code: str = "bank_account_in_use", message: str | None = None) -> None:
        super().__init__(code, message)


class BankEventConflictError(BankingError):
    """Raised when resolving a bank event conflicts with its current state."""

    def __init__(self, code: str = "bank_event_conflict", message: str | None = None) -> None:
        super().__init__(code, message)


class TopupError(BankingError):
    """Raised on invalid or disallowed wallet topup operations."""

    def __init__(self, code: str = "topup_error", message: str | None = None) -> None:
        super().__init__(code, message)


@dataclass(frozen=True)
class BankSettingsView:
    """Public/admin bank settings projection without any webhook secret material."""

    bot_id: int
    provider: str
    environment: str
    bank_code: str
    account_number: str
    account_name: str
    is_enabled: bool
    has_webhook_secret: bool
    version: int
    webhook_url: str | None
    updated_at: datetime | None


@dataclass(frozen=True)
class BankEventView:
    """Admin-facing bank event projection without raw encrypted payloads."""

    id: int
    bot_id: int
    provider: str
    environment: str
    provider_transaction_id: str
    amount_vnd: int
    account_number: str
    bank_code: str
    detected_code: str | None
    transferred_at: datetime
    status: str
    reason_code: str
    matched_topup_id: int | None
    matched_user_id: int | None
    wallet_transaction_id: int | None
    resolved_by_user_id: int | None
    resolution_reason: str
    resolved_at: datetime | None
    created_at: datetime


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_account_number(account_number: str | None) -> str:
    """Strip non-alphanumeric separators while preserving leading zeros."""
    if not account_number:
        return ""
    return "".join(ch for ch in str(account_number) if ch.isalnum()).upper()


def normalize_bank_account(bank_code: str, account_number: str) -> str | None:
    """Return canonical '<BANK_CODE>:<ACCOUNT_NUMBER>' preserving leading zeros, or None."""
    clean_bank = "".join((bank_code or "").strip().upper().split())
    clean_acct = normalize_account_number(account_number)
    if not clean_bank or not clean_acct:
        return None
    return f"{clean_bank}:{clean_acct}"


def build_webhook_url(bot_id: int, public_webhook_base_url: str | None) -> str | None:
    if not public_webhook_base_url:
        return None
    base = public_webhook_base_url.strip().rstrip("/")
    if not base:
        return None
    return f"{base}/webhooks/bank/sepay/{bot_id}"


def bank_settings_to_view(
    bot_id: int,
    row: BotBankSetting | None,
    *,
    public_webhook_base_url: str | None = None,
) -> BankSettingsView:
    webhook_url = build_webhook_url(bot_id, public_webhook_base_url)
    if row is None:
        return BankSettingsView(
            bot_id=bot_id,
            provider="sepay",
            environment="test",
            bank_code="",
            account_number="",
            account_name="",
            is_enabled=False,
            has_webhook_secret=False,
            version=0,
            webhook_url=webhook_url,
            updated_at=None,
        )
    return BankSettingsView(
        bot_id=row.bot_id,
        provider=row.provider,
        environment=row.environment,
        bank_code=row.bank_code,
        account_number=row.account_number,
        account_name=row.account_name,
        is_enabled=bool(row.is_enabled),
        has_webhook_secret=bool(row.webhook_secret_encrypted),
        version=int(row.version),
        webhook_url=webhook_url,
        updated_at=ensure_utc(row.updated_at) if row.updated_at is not None else None,
    )


def bank_event_to_view(row: BankEvent) -> BankEventView:
    return BankEventView(
        id=int(row.id),
        bot_id=int(row.bot_id),
        provider=row.provider,
        environment=row.environment,
        provider_transaction_id=row.provider_transaction_id,
        amount_vnd=int(row.amount_vnd),
        account_number=row.account_number,
        bank_code=row.bank_code,
        detected_code=row.detected_code,
        transferred_at=ensure_utc(row.transferred_at),
        status=row.status,
        reason_code=row.reason_code,
        matched_topup_id=int(row.matched_topup_id) if row.matched_topup_id is not None else None,
        matched_user_id=int(row.matched_user_id) if row.matched_user_id is not None else None,
        wallet_transaction_id=(
            int(row.wallet_transaction_id) if row.wallet_transaction_id is not None else None
        ),
        resolved_by_user_id=(
            int(row.resolved_by_user_id) if row.resolved_by_user_id is not None else None
        ),
        resolution_reason=row.resolution_reason,
        resolved_at=ensure_utc(row.resolved_at) if row.resolved_at is not None else None,
        created_at=ensure_utc(row.created_at),
    )


async def _verify_bot_scope(session: AsyncSession, scope: StoreScope) -> BotInstance:
    bot = await session.scalar(
        select(BotInstance).where(
            BotInstance.id == scope.bot_id,
            BotInstance.tenant_id == scope.tenant_id,
        )
    )
    if bot is None:
        raise BankingError("bot_not_found", "Bot not found for this tenant scope.")
    return bot


async def _lock_bot(session: AsyncSession, scope: StoreScope) -> BotInstance:
    try:
        return await lock_bot_for_store(session, scope)
    except WalletError as exc:
        raise BankingError(exc.code, str(exc)) from exc


async def get_bank_settings(
    session: AsyncSession,
    scope: StoreScope,
    *,
    public_webhook_base_url: str | None = None,
) -> BankSettingsView:
    """Return bank settings view for a bot (defaults to disabled when unconfigured)."""
    await _verify_bot_scope(session, scope)
    row = await session.scalar(select(BotBankSetting).where(BotBankSetting.bot_id == scope.bot_id))
    return bank_settings_to_view(scope.bot_id, row, public_webhook_base_url=public_webhook_base_url)


async def has_pending_topups_or_reviews(session: AsyncSession, scope: StoreScope) -> bool:
    """Return True if the bot has any pending wallet topups or needs_review bank events."""
    pending_topup = await session.scalar(
        select(WalletTopup.id)
        .where(WalletTopup.bot_id == scope.bot_id, WalletTopup.status == "pending")
        .limit(1)
    )
    if pending_topup is not None:
        return True
    pending_review = await session.scalar(
        select(BankEvent.id)
        .where(BankEvent.bot_id == scope.bot_id, BankEvent.status == "needs_review")
        .limit(1)
    )
    return pending_review is not None


async def save_bank_settings(
    session: AsyncSession,
    scope: StoreScope,
    cipher: SecretCipher,
    *,
    expected_version: int,
    environment: str,
    bank_code: str,
    account_number: str,
    account_name: str,
    webhook_secret: str | None = None,
    clear_webhook_secret: bool = False,
    is_enabled: bool = False,
    actor_user_id: int | None = None,
    public_webhook_base_url: str | None = None,
) -> BankSettingsView:
    """Save per-bot SePay bank settings with optimistic locking and audit logging."""
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise BankingError("invalid_version", "expected_version must be a non-negative integer.")
    if expected_version < 0:
        raise BankingError("invalid_version", "expected_version must be non-negative.")

    clean_env = (environment or "").strip().lower()
    if clean_env not in _ALLOWED_ENVIRONMENTS:
        raise BankingError("invalid_environment", "environment must be 'test' or 'live'.")

    clean_bank_code = "".join((bank_code or "").strip().upper().split())
    clean_account_number = normalize_account_number(account_number)
    clean_account_name = (account_name or "").strip()
    if len(clean_bank_code) > 32:
        raise BankingError("invalid_bank_code", "bank_code exceeds 32 characters.")
    if len(clean_account_number) > 64:
        raise BankingError("invalid_account_number", "account_number exceeds 64 characters.")
    if len(clean_account_name) > 120:
        raise BankingError("invalid_account_name", "account_name exceeds 120 characters.")

    normalized = normalize_bank_account(clean_bank_code, clean_account_number)

    await _lock_bot(session, scope)
    existing = await session.scalar(
        select(BotBankSetting).where(BotBankSetting.bot_id == scope.bot_id).with_for_update()
    )
    current_version = int(existing.version) if existing is not None else 0
    if expected_version != current_version:
        raise BankSettingsConflictError(
            "bank_settings_conflict",
            "Bank settings were modified by another request. Reload and retry.",
        )

    old_secret_enc = existing.webhook_secret_encrypted if existing is not None else None
    secret_changed = False
    if clear_webhook_secret:
        new_secret_enc = None
        secret_changed = old_secret_enc is not None
    elif webhook_secret is not None and webhook_secret.strip():
        new_secret_enc = cipher.encrypt(webhook_secret.strip())
        secret_changed = True
    else:
        new_secret_enc = old_secret_enc

    target_enabled = bool(is_enabled)
    if target_enabled and (
        not clean_bank_code
        or not clean_account_number
        or not clean_account_name
        or normalized is None
        or not new_secret_enc
    ):
        raise BankingError(
            "bank_settings_incomplete",
            "bank_code, account_number, account_name, and webhook_secret are required to enable.",
        )

    old_env = existing.environment if existing is not None else None
    old_normalized = existing.normalized_account if existing is not None else None
    account_changed = existing is not None and (
        old_normalized != normalized or old_env != clean_env
    )
    if (
        existing is not None
        and old_normalized is not None
        and account_changed
        and await has_pending_topups_or_reviews(session, scope)
    ):
        raise BankSettingsConflictError(
            "bank_account_switch_blocked",
            "Cannot change bank account or environment while pending topups or reviews exist.",
        )

    if normalized is not None:
        conflict_bot_id = await session.scalar(
            select(BotBankSetting.bot_id).where(
                BotBankSetting.environment == clean_env,
                BotBankSetting.normalized_account == normalized,
                BotBankSetting.bot_id != scope.bot_id,
            )
        )
        if conflict_bot_id is not None:
            raise BankAccountInUseError(
                "bank_account_in_use",
                "This bank account is already assigned to another bot in the same environment.",
            )

    old_enabled = bool(existing.is_enabled) if existing is not None else False
    enabled_changed = (
        existing is None
        and target_enabled
        or (existing is not None and old_enabled != target_enabled)
    )
    now = datetime.now(UTC)

    try:
        async with session.begin_nested():
            if existing is None:
                row = BotBankSetting(
                    bot_id=scope.bot_id,
                    provider="sepay",
                    environment=clean_env,
                    bank_code=clean_bank_code,
                    account_number=clean_account_number,
                    account_name=clean_account_name,
                    normalized_account=normalized,
                    webhook_secret_encrypted=new_secret_enc,
                    is_enabled=target_enabled,
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                existing.environment = clean_env
                existing.bank_code = clean_bank_code
                existing.account_number = clean_account_number
                existing.account_name = clean_account_name
                existing.normalized_account = normalized
                existing.webhook_secret_encrypted = new_secret_enc
                existing.is_enabled = target_enabled
                existing.version = current_version + 1
                existing.updated_at = now
                row = existing
            await session.flush()
    except IntegrityError as exc:
        raise BankAccountInUseError(
            "bank_account_in_use",
            "This bank account is already assigned to another bot in the same environment.",
        ) from exc

    audit_actor_id = (
        str(actor_user_id)
        if actor_user_id is not None and not isinstance(actor_user_id, bool)
        else scope.actor_id
    )
    audit_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind=scope.actor_kind,
        actor_id=audit_actor_id,
    )
    recorded_any = False
    if account_changed or (existing is None and normalized is not None):
        await record_store_audit(
            session,
            audit_scope,
            action="bank_settings.account_changed",
            entity_type="bank_settings",
            entity_id=str(scope.bot_id),
            reason_code=f"env:{clean_env}",
        )
        recorded_any = True
    if secret_changed:
        await record_store_audit(
            session,
            audit_scope,
            action=(
                "bank_settings.secret_cleared"
                if clear_webhook_secret
                else "bank_settings.secret_rotated"
            ),
            entity_type="bank_settings",
            entity_id=str(scope.bot_id),
            reason_code=f"env:{clean_env}",
        )
        recorded_any = True
    if enabled_changed:
        await record_store_audit(
            session,
            audit_scope,
            action="bank_settings.enabled" if target_enabled else "bank_settings.disabled",
            entity_type="bank_settings",
            entity_id=str(scope.bot_id),
            reason_code=f"env:{clean_env}",
        )
        recorded_any = True
    if not recorded_any:
        await record_store_audit(
            session,
            audit_scope,
            action="bank_settings.updated",
            entity_type="bank_settings",
            entity_id=str(scope.bot_id),
            reason_code=f"env:{clean_env}",
        )

    return bank_settings_to_view(scope.bot_id, row, public_webhook_base_url=public_webhook_base_url)


async def create_topup_row(
    session: AsyncSession,
    *,
    bot_id: int,
    telegram_user_id: int,
    request_key: str,
    full_code: str,
    expected_vnd: int,
    environment: str,
    bank_code: str,
    account_number: str,
    account_name: str,
    expires_at: datetime,
    status: str = "pending",
    created_at: datetime | None = None,
) -> WalletTopup:
    """Insert a WalletTopup row inside the caller's transaction (never commits)."""
    row = WalletTopup(
        bot_id=bot_id,
        telegram_user_id=telegram_user_id,
        request_key=request_key,
        full_code=full_code,
        expected_vnd=expected_vnd,
        environment=environment,
        bank_code=bank_code,
        account_number=account_number,
        account_name=account_name,
        status=status,
        expires_at=ensure_utc(expires_at),
        created_at=ensure_utc(created_at) if created_at is not None else datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return row


async def get_topup_by_code(
    session: AsyncSession,
    bot_id: int,
    full_code: str,
    *,
    for_update: bool = False,
) -> WalletTopup | None:
    clean_code = (full_code or "").strip().upper()
    if not clean_code:
        return None
    stmt = select(WalletTopup).where(
        WalletTopup.bot_id == bot_id,
        WalletTopup.full_code == clean_code,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def get_topup_by_request_key(
    session: AsyncSession,
    bot_id: int,
    request_key: str,
    *,
    for_update: bool = False,
) -> WalletTopup | None:
    clean_key = (request_key or "").strip()
    if not clean_key:
        return None
    stmt = select(WalletTopup).where(
        WalletTopup.bot_id == bot_id,
        WalletTopup.request_key == clean_key,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def get_bank_event(
    session: AsyncSession,
    bot_id: int,
    event_id: int,
    *,
    for_update: bool = False,
) -> BankEvent | None:
    if isinstance(event_id, bool) or not isinstance(event_id, int):
        return None
    if event_id <= 0 or event_id > INT64_MAX:
        return None
    stmt = select(BankEvent).where(
        BankEvent.bot_id == bot_id,
        BankEvent.id == event_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def list_bank_events(
    session: AsyncSession,
    scope: StoreScope,
    *,
    status: str | None = None,
    reason_code: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[BankEventView], int]:
    """List bank events strictly scoped to a single bot with pagination."""
    await _verify_bot_scope(session, scope)
    safe_limit = max(1, min(100, int(limit)))
    safe_offset = max(0, int(offset))

    filters = [BankEvent.bot_id == scope.bot_id]
    if status is not None and status.strip():
        clean_status = status.strip().lower()
        if clean_status not in _ALLOWED_EVENT_STATUSES:
            raise BankingError("invalid_status", "Unsupported bank event status filter.")
        filters.append(BankEvent.status == clean_status)
    if reason_code is not None and reason_code.strip():
        filters.append(BankEvent.reason_code == reason_code.strip()[:64])

    total = int(await session.scalar(select(func.count(BankEvent.id)).where(*filters)) or 0)
    rows = list(
        (
            await session.scalars(
                select(BankEvent)
                .where(*filters)
                .order_by(BankEvent.created_at.desc(), BankEvent.id.desc())
                .limit(safe_limit)
                .offset(safe_offset)
            )
        ).all()
    )
    return [bank_event_to_view(row) for row in rows], total


__all__ = [
    "BankAccountInUseError",
    "BankEventConflictError",
    "BankEventView",
    "BankSettingsConflictError",
    "BankSettingsView",
    "BankingError",
    "TopupError",
    "bank_event_to_view",
    "bank_settings_to_view",
    "build_webhook_url",
    "create_topup_row",
    "ensure_utc",
    "get_bank_event",
    "get_bank_settings",
    "get_topup_by_code",
    "get_topup_by_request_key",
    "has_pending_topups_or_reviews",
    "list_bank_events",
    "normalize_account_number",
    "normalize_bank_account",
    "save_bank_settings",
]
