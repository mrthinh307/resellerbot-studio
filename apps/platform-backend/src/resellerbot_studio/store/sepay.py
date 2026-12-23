import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.banking import (
    BankEventConflictError,
    BankEventView,
    BankingError,
    bank_event_to_view,
    ensure_utc,
    get_bank_event,
    get_topup_by_code,
    normalize_account_number,
)
from resellerbot_studio.db.models import (
    BankEvent,
    BotBankSetting,
    BotInstance,
    BotWallet,
    UserPreference,
    WalletTopup,
)
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import enqueue
from resellerbot_studio.db.wallets import (
    WalletConflictError,
    WalletError,
    lock_bot_for_store,
    post_entry,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import INT64_MAX, StoreScope

MAX_WEBHOOK_BODY_BYTES = 262_144
SIGNATURE_MAX_SKEW_SECONDS = 300

try:
    VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
except (ZoneInfoNotFoundError, KeyError, ValueError):
    VN_TZ = timezone(timedelta(hours=7))  # type: ignore[assignment]

_TOPUP_CODE_RE = re.compile(r"(?<![A-Z0-9])(NP[A-HJ-NP-Z2-9]{16})(?![A-Z0-9])", re.IGNORECASE)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

OutcomeKind = Literal["credited", "needs_review", "duplicate", "ignored_outgoing", "anomaly"]


class WebhookAuthError(Exception):
    """Raised when webhook authentication fails; never creates DB review rows."""

    def __init__(self, code: str = "invalid_signature", message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class WebhookPayloadError(Exception):
    """Raised when webhook payload is oversized, malformed JSON, or missing required fields."""

    def __init__(self, code: str = "invalid_payload", message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


@dataclass(frozen=True)
class ParsedSePayEvent:
    provider_transaction_id: str
    transfer_type: str
    amount_vnd: int
    bank_code: str
    account_number: str
    sub_account: str
    raw_code: str
    raw_content: str
    transferred_at: datetime
    payload_hash: str
    detected_code: str | None
    ambiguous_code: bool
    candidate_codes: tuple[str, ...]


@dataclass(frozen=True)
class WebhookOutcome:
    outcome: OutcomeKind
    event_id: int | None = None
    reason_code: str = ""
    wallet_transaction_id: int | None = None
    topup_id: int | None = None


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return ensure_utc(now)


def verify_sepay_signature(
    raw_body: bytes,
    *,
    secret: str,
    signature_header: str | None,
    timestamp_header: str | None,
    now_ts: int | None = None,
) -> bool:
    """Verify SePay HMAC-SHA256 signature over '<timestamp>.<raw_body>' with 300s skew guard."""
    if not isinstance(raw_body, (bytes, bytearray)) or len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        return False
    if not secret or not secret.strip() or not signature_header or not timestamp_header:
        return False

    ts_str = timestamp_header.strip()
    if not (ts_str.isascii() and ts_str.isdigit()):
        return False
    try:
        ts = int(ts_str)
    except ValueError:
        return False

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current_ts - ts) > SIGNATURE_MAX_SKEW_SECONDS:
        return False

    sig = signature_header.strip()
    if sig.lower().startswith("sha256="):
        sig = sig[7:].strip()
    sig_lower = sig.lower()
    if not _HEX64_RE.fullmatch(sig_lower):
        return False

    signing_input = f"{ts_str}.".encode("utf-8") + bytes(raw_body)
    expected = hmac.new(secret.strip().encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig_lower)


def _parse_transaction_date(raw_value: object) -> datetime:
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise WebhookPayloadError("invalid_transaction_date", "transactionDate is required.")
    cleaned = raw_value.strip()
    dt: datetime | None = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        try:
            dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError as exc:
            raise WebhookPayloadError(
                "invalid_transaction_date", "Unable to parse transactionDate."
            ) from exc
    if dt.tzinfo is None:
        return dt.replace(tzinfo=VN_TZ).astimezone(UTC)
    return dt.astimezone(UTC)


def _extract_codes(raw_code: str, raw_content: str) -> tuple[str | None, bool, tuple[str, ...]]:
    seen: list[str] = []
    for source in (raw_code, raw_content):
        if not source:
            continue
        for match in _TOPUP_CODE_RE.findall(source):
            upper = match.upper()
            if upper not in seen:
                seen.append(upper)
    if len(seen) == 0:
        return None, False, ()
    if len(seen) == 1:
        return seen[0], False, (seen[0],)
    return None, True, tuple(seen)


def _compute_payload_hash(
    *,
    tx_id: str,
    transfer_type: str,
    amount_vnd: int,
    account_number: str,
    sub_account: str,
    bank_code: str,
    raw_code: str,
    raw_content: str,
    transferred_at: datetime,
) -> str:
    canonical = json.dumps(
        [
            tx_id,
            transfer_type,
            amount_vnd,
            account_number,
            sub_account,
            bank_code,
            raw_code,
            raw_content,
            transferred_at.isoformat(),
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def parse_sepay_payload(raw_body: bytes) -> ParsedSePayEvent:
    """Validate and normalize a SePay webhook JSON payload."""
    if not isinstance(raw_body, (bytes, bytearray)):
        raise WebhookPayloadError("invalid_payload", "Body must be bytes.")
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise WebhookPayloadError("payload_too_large", "Webhook body exceeds size limit.")
    try:
        payload = json.loads(bytes(raw_body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookPayloadError("invalid_json", "Webhook body is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise WebhookPayloadError("invalid_payload", "Webhook payload must be a JSON object.")

    raw_id = payload.get("id")
    if isinstance(raw_id, bool) or raw_id is None:
        raise WebhookPayloadError("invalid_transaction_id", "Transaction id is required.")
    if isinstance(raw_id, int):
        if raw_id <= 0:
            raise WebhookPayloadError("invalid_transaction_id", "Transaction id must be positive.")
        tx_id = str(raw_id)
    elif isinstance(raw_id, str):
        tx_id = raw_id.strip()
        if not tx_id or len(tx_id) > 128:
            raise WebhookPayloadError("invalid_transaction_id", "Invalid transaction id.")
    else:
        raise WebhookPayloadError("invalid_transaction_id", "Invalid transaction id.")

    raw_type = payload.get("transferType")
    if not isinstance(raw_type, str):
        raise WebhookPayloadError("invalid_transfer_type", "transferType must be 'in' or 'out'.")
    transfer_type = raw_type.strip().lower()
    if transfer_type not in {"in", "out"}:
        raise WebhookPayloadError("invalid_transfer_type", "transferType must be 'in' or 'out'.")

    raw_amount = payload.get("transferAmount")
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, int):
        raise WebhookPayloadError("invalid_amount", "transferAmount must be a positive integer.")
    if raw_amount <= 0 or raw_amount > INT64_MAX:
        raise WebhookPayloadError("invalid_amount", "transferAmount must be within int64 range.")

    bank_code = str(payload.get("gateway") or "").strip().upper()[:32]
    account_number = normalize_account_number(
        payload.get("accountNumber") if isinstance(payload.get("accountNumber"), str) else ""
    )[:64]
    sub_account = normalize_account_number(
        payload.get("subAccount") if isinstance(payload.get("subAccount"), str) else ""
    )[:64]
    raw_code = str(payload.get("code") or "").strip() if payload.get("code") is not None else ""
    raw_content = (
        str(payload.get("content") or "").strip() if payload.get("content") is not None else ""
    )
    transferred_at = _parse_transaction_date(payload.get("transactionDate"))

    detected_code, ambiguous_code, candidate_codes = _extract_codes(raw_code, raw_content)
    payload_hash = _compute_payload_hash(
        tx_id=tx_id,
        transfer_type=transfer_type,
        amount_vnd=raw_amount,
        account_number=account_number,
        sub_account=sub_account,
        bank_code=bank_code,
        raw_code=raw_code,
        raw_content=raw_content,
        transferred_at=transferred_at,
    )

    return ParsedSePayEvent(
        provider_transaction_id=tx_id,
        transfer_type=transfer_type,
        amount_vnd=raw_amount,
        bank_code=bank_code,
        account_number=account_number,
        sub_account=sub_account,
        raw_code=raw_code,
        raw_content=raw_content,
        transferred_at=transferred_at,
        payload_hash=payload_hash,
        detected_code=detected_code,
        ambiguous_code=ambiguous_code,
        candidate_codes=candidate_codes,
    )


def _build_redacted_summary(parsed: ParsedSePayEvent) -> str:
    acct = parsed.account_number or parsed.sub_account
    summary = {
        "provider_transaction_id": parsed.provider_transaction_id,
        "transfer_type": parsed.transfer_type,
        "amount_vnd": parsed.amount_vnd,
        "bank_code": parsed.bank_code,
        "account_tail": acct[-4:] if len(acct) >= 4 else acct,
        "detected_code": parsed.detected_code,
        "ambiguous_code": parsed.ambiguous_code,
        "transferred_at": parsed.transferred_at.isoformat(),
        "content_excerpt": parsed.raw_content[:120],
    }
    return json.dumps(summary, separators=(",", ":"), ensure_ascii=True)


async def _find_existing_event(
    session: AsyncSession, bot_id: int, env: str, tx_id: str
) -> BankEvent | None:
    return await session.scalar(
        select(BankEvent)
        .where(
            BankEvent.bot_id == bot_id,
            BankEvent.provider == "sepay",
            BankEvent.environment == env,
            BankEvent.provider_transaction_id == tx_id,
        )
        .with_for_update()
    )


async def _handle_existing_event(
    session: AsyncSession,
    scope: StoreScope,
    existing: BankEvent,
    parsed: ParsedSePayEvent,
) -> WebhookOutcome:
    if existing.payload_hash == parsed.payload_hash:
        return WebhookOutcome(
            outcome="duplicate",
            event_id=int(existing.id),
            reason_code=existing.reason_code,
            wallet_transaction_id=(
                int(existing.wallet_transaction_id)
                if existing.wallet_transaction_id is not None
                else None
            ),
            topup_id=int(existing.matched_topup_id)
            if existing.matched_topup_id is not None
            else None,
        )
    if existing.status != "credited":
        existing.status = "anomaly"
        existing.reason_code = "payload_hash_mismatch"
    await record_store_audit(
        session,
        scope,
        action="bank_event.payload_anomaly",
        entity_type="bank_event",
        entity_id=str(existing.id),
        reason_code="payload_hash_mismatch",
        delta_vnd=parsed.amount_vnd,
    )
    return WebhookOutcome(
        outcome="anomaly",
        event_id=int(existing.id),
        reason_code="payload_hash_mismatch",
        wallet_transaction_id=(
            int(existing.wallet_transaction_id)
            if existing.wallet_transaction_id is not None
            else None
        ),
        topup_id=int(existing.matched_topup_id) if existing.matched_topup_id is not None else None,
    )


async def process_sepay_webhook(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    *,
    bot_id: int,
    raw_body: bytes,
    signature_header: str | None,
    timestamp_header: str | None,
    now: datetime | None = None,
) -> WebhookOutcome:
    """Authenticate, parse, deduplicate, and atomically credit or queue a SePay webhook event."""
    if not isinstance(raw_body, (bytes, bytearray)):
        raise WebhookPayloadError("invalid_payload", "Body must be bytes.")
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise WebhookPayloadError("payload_too_large", "Webhook body exceeds size limit.")
    if isinstance(bot_id, bool) or not isinstance(bot_id, int) or bot_id <= 0 or bot_id > INT64_MAX:
        raise WebhookAuthError("invalid_signature")

    current_time = _utc_now(now)

    # Pre-check auth outside any mutating transaction: failures NEVER insert review rows.
    async with session_factory() as session:
        bot_row = await session.scalar(select(BotInstance).where(BotInstance.id == bot_id))
        if bot_row is None:
            raise WebhookAuthError("invalid_signature")
        settings_row = await session.scalar(
            select(BotBankSetting).where(BotBankSetting.bot_id == bot_id)
        )
        if settings_row is None or not settings_row.webhook_secret_encrypted:
            raise WebhookAuthError("missing_secret")
        tenant_id = int(bot_row.tenant_id)
        encrypted_secret = settings_row.webhook_secret_encrypted

    try:
        webhook_secret = cipher.decrypt(encrypted_secret)
    except ValueError as exc:
        raise WebhookAuthError("missing_secret") from exc

    if not verify_sepay_signature(
        bytes(raw_body),
        secret=webhook_secret,
        signature_header=signature_header,
        timestamp_header=timestamp_header,
        now_ts=int(current_time.timestamp()),
    ):
        raise WebhookAuthError("invalid_signature")

    parsed = parse_sepay_payload(bytes(raw_body))
    if parsed.transfer_type != "in":
        return WebhookOutcome(outcome="ignored_outgoing")

    scope = StoreScope(bot_id=bot_id, tenant_id=tenant_id, actor_kind="webhook", actor_id="sepay")
    raw_summary_enc = cipher.encrypt(_build_redacted_summary(parsed))

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise WebhookAuthError("invalid_signature") from exc

        settings = await session.scalar(
            select(BotBankSetting).where(BotBankSetting.bot_id == bot_id).with_for_update()
        )
        if settings is None or not settings.webhook_secret_encrypted:
            raise WebhookAuthError("missing_secret")

        env = settings.environment
        existing = await _find_existing_event(session, bot_id, env, parsed.provider_transaction_id)
        if existing is not None:
            return await _handle_existing_event(session, scope, existing, parsed)

        expected_acct = normalize_account_number(settings.account_number)
        account_matched = bool(expected_acct) and (
            parsed.account_number == expected_acct
            or (bool(parsed.sub_account) and parsed.sub_account == expected_acct)
        )

        review_reason: str | None = None
        topup: WalletTopup | None = None
        if not account_matched:
            review_reason = "account_mismatch"
        elif parsed.ambiguous_code:
            review_reason = "ambiguous_code"
        elif not parsed.detected_code:
            review_reason = "missing_code"
        else:
            topup = await get_topup_by_code(session, bot_id, parsed.detected_code, for_update=True)
            if topup is None:
                review_reason = "code_not_found"
            elif topup.status == "paid":
                review_reason = "topup_already_paid"
            elif topup.status != "pending":
                review_reason = f"topup_{topup.status}"
            elif topup.environment != env:
                review_reason = "environment_mismatch"
            elif normalize_account_number(topup.account_number) != expected_acct:
                review_reason = "account_snapshot_mismatch"
            elif parsed.transferred_at > ensure_utc(topup.expires_at):
                review_reason = "topup_expired"
            elif parsed.amount_vnd != int(topup.expected_vnd):
                review_reason = "amount_mismatch"
            elif bot.status != "active":
                review_reason = "bot_not_active"

        try:
            async with session.begin_nested():
                event = BankEvent(
                    bot_id=bot_id,
                    provider="sepay",
                    environment=env,
                    provider_transaction_id=parsed.provider_transaction_id,
                    payload_hash=parsed.payload_hash,
                    amount_vnd=parsed.amount_vnd,
                    account_number=parsed.account_number or parsed.sub_account,
                    bank_code=parsed.bank_code,
                    detected_code=parsed.detected_code,
                    transferred_at=parsed.transferred_at,
                    status="needs_review" if review_reason is not None else "credited",
                    reason_code=review_reason or "",
                    matched_topup_id=int(topup.id) if topup is not None else None,
                    matched_user_id=int(topup.telegram_user_id) if topup is not None else None,
                    raw_summary_encrypted=raw_summary_enc,
                    resolved_at=current_time if review_reason is None else None,
                    created_at=current_time,
                )
                session.add(event)
                await session.flush()

                if review_reason is not None:
                    return WebhookOutcome(
                        outcome="needs_review",
                        event_id=int(event.id),
                        reason_code=review_reason,
                        topup_id=int(topup.id) if topup is not None else None,
                    )

                assert topup is not None
                receipt = await post_entry(
                    session,
                    scope,
                    int(topup.telegram_user_id),
                    kind="deposit",
                    delta_vnd=parsed.amount_vnd,
                    idempotency_key=f"bank:sepay:{env}:{parsed.provider_transaction_id}",
                    ref_type="bank_event",
                    ref_id=str(event.id),
                    actor_kind="webhook",
                    actor_id="sepay",
                    reason=f"Topup {topup.full_code}",
                )
                event.wallet_transaction_id = receipt.transaction_id
                topup.status = "paid"
                topup.paid_at = current_time
                if topup.request_key.startswith("paynow:"):
                    await enqueue(
                        session,
                        scope,
                        kind="checkout_auto_pay",
                        ref_id=f"{topup.id}:{event.id}",
                        dedup_key=f"checkout_auto_pay:{topup.id}",
                        available_at=current_time,
                    )
                else:
                    await enqueue(
                        session,
                        scope,
                        kind="telegram_notify_customer",
                        ref_id=f"deposit:{event.id}",
                        dedup_key=f"notify:deposit:{event.id}",
                        available_at=current_time,
                    )
                await session.flush()
                return WebhookOutcome(
                    outcome="credited",
                    event_id=int(event.id),
                    wallet_transaction_id=receipt.transaction_id,
                    topup_id=int(topup.id),
                )
        except IntegrityError:
            concurrent = await _find_existing_event(
                session, bot_id, env, parsed.provider_transaction_id
            )
            if concurrent is not None:
                return await _handle_existing_event(session, scope, concurrent, parsed)
            raise


async def _customer_belongs_to_bot(
    session: AsyncSession, bot_id: int, telegram_user_id: int, matched_user_id: int | None
) -> bool:
    if matched_user_id is not None and int(matched_user_id) == telegram_user_id:
        return True
    pref = await session.scalar(
        select(UserPreference.telegram_user_id).where(
            UserPreference.bot_id == bot_id,
            UserPreference.telegram_user_id == telegram_user_id,
        )
    )
    if pref is not None:
        return True
    wallet = await session.scalar(
        select(BotWallet.telegram_user_id).where(
            BotWallet.bot_id == bot_id,
            BotWallet.telegram_user_id == telegram_user_id,
        )
    )
    return wallet is not None


async def resolve_bank_event(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    *,
    event_id: int,
    decision: Literal["credit", "reject"],
    telegram_user_id: int | None,
    reason: str,
    actor_user_id: int,
    idempotency_key: str,
    now: datetime | None = None,
) -> BankEventView:
    """Resolve an unmatched bank event as either credited (exact event amount) or rejected."""
    if decision not in {"credit", "reject"}:
        raise BankingError("invalid_decision", "decision must be 'credit' or 'reject'.")
    clean_reason = (reason or "").strip()
    if not clean_reason or len(clean_reason) > 255:
        raise BankingError(
            "reason_required", "A non-blank resolution reason (<=255 chars) is required."
        )
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
        raise BankingError("invalid_actor", "actor_user_id must be a positive integer.")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise BankingError("invalid_idempotency_key", "idempotency_key is required.")

    current_time = _utc_now(now)
    audit_scope = StoreScope(
        bot_id=scope.bot_id,
        tenant_id=scope.tenant_id,
        actor_kind=scope.actor_kind,
        actor_id=str(actor_user_id),
    )

    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise BankingError(exc.code, str(exc)) from exc

        event = await get_bank_event(session, scope.bot_id, event_id, for_update=True)
        if event is None:
            raise BankingError("bank_event_not_found", "Bank event not found for this bot.")

        if event.status == "credited":
            if decision == "credit" and (
                telegram_user_id is None
                or (
                    event.matched_user_id is not None
                    and int(event.matched_user_id) == telegram_user_id
                )
            ):
                return bank_event_to_view(event)
            raise BankEventConflictError(
                "bank_event_already_resolved", "Bank event was already credited."
            )
        if event.status == "rejected":
            if decision == "reject":
                return bank_event_to_view(event)
            raise BankEventConflictError(
                "bank_event_already_resolved", "Bank event was already rejected."
            )

        if decision == "reject":
            event.status = "rejected"
            event.resolved_by_user_id = actor_user_id
            event.resolution_reason = clean_reason
            event.resolved_at = current_time
            await record_store_audit(
                session,
                audit_scope,
                action="bank_event.rejected",
                entity_type="bank_event",
                entity_id=str(event.id),
                reason_code=clean_reason[:64],
            )
            await session.flush()
            return bank_event_to_view(event)

        if event.status == "anomaly" or event.reason_code == "account_mismatch":
            raise BankEventConflictError(
                "bank_event_not_creditable",
                "Anomaly and account_mismatch bank events cannot be credited.",
            )

        if (
            isinstance(telegram_user_id, bool)
            or not isinstance(telegram_user_id, int)
            or telegram_user_id <= 0
            or telegram_user_id > INT64_MAX
        ):
            raise BankingError("invalid_user_id", "A valid positive telegram_user_id is required.")

        if not await _customer_belongs_to_bot(
            session, scope.bot_id, telegram_user_id, event.matched_user_id
        ):
            raise BankingError("customer_not_found", "Customer does not belong to this bot.")

        # Shared bank-transaction idempotency key guarantees webhook + admin resolve credit once.
        ledger_idem_key = (
            f"bank:{event.provider}:{event.environment}:{event.provider_transaction_id}"
        )
        try:
            receipt = await post_entry(
                session,
                audit_scope,
                telegram_user_id,
                kind="deposit",
                delta_vnd=int(event.amount_vnd),
                idempotency_key=ledger_idem_key,
                ref_type="bank_event",
                ref_id=str(event.id),
                actor_kind=audit_scope.actor_kind,
                actor_id=str(actor_user_id),
                reason=clean_reason,
            )
        except WalletConflictError as exc:
            raise BankEventConflictError("bank_event_conflict", str(exc)) from exc

        event.status = "credited"
        event.matched_user_id = telegram_user_id
        event.wallet_transaction_id = receipt.transaction_id
        event.resolved_by_user_id = actor_user_id
        event.resolution_reason = clean_reason
        event.resolved_at = current_time

        enqueued_paynow = False
        if event.matched_topup_id is not None:
            topup = await session.scalar(
                select(WalletTopup)
                .where(
                    WalletTopup.bot_id == scope.bot_id,
                    WalletTopup.id == event.matched_topup_id,
                )
                .with_for_update()
            )
            if topup is not None and topup.status in {"pending", "expired"}:
                topup.status = "paid"
                topup.paid_at = current_time
            if (
                topup is not None
                and topup.request_key.startswith("paynow:")
                and int(topup.telegram_user_id) == telegram_user_id
            ):
                await enqueue(
                    session,
                    audit_scope,
                    kind="checkout_auto_pay",
                    ref_id=f"{topup.id}:{event.id}",
                    dedup_key=f"checkout_auto_pay:{topup.id}",
                    available_at=current_time,
                )
                enqueued_paynow = True

        if not enqueued_paynow:
            await enqueue(
                session,
                audit_scope,
                kind="telegram_notify_customer",
                ref_id=f"deposit:{event.id}",
                dedup_key=f"notify:deposit:{event.id}",
                available_at=current_time,
            )
        await record_store_audit(
            session,
            audit_scope,
            action="bank_event.credited",
            entity_type="bank_event",
            entity_id=str(event.id),
            reason_code=clean_reason[:64],
            delta_vnd=int(event.amount_vnd),
        )
        await session.flush()
        return bank_event_to_view(event)


__all__ = [
    "MAX_WEBHOOK_BODY_BYTES",
    "SIGNATURE_MAX_SKEW_SECONDS",
    "VN_TZ",
    "OutcomeKind",
    "ParsedSePayEvent",
    "WebhookAuthError",
    "WebhookOutcome",
    "WebhookPayloadError",
    "parse_sepay_payload",
    "process_sepay_webhook",
    "resolve_bank_event",
    "verify_sepay_signature",
]
