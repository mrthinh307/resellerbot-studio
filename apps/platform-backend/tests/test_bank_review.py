import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.banking import (
    BankEventConflictError,
    list_bank_events,
    save_bank_settings,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, StoreJob, UserPreference, WalletTopup
from resellerbot_studio.db.store_audit import list_store_audit
from resellerbot_studio.db.wallets import get_balance, list_entries
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.sepay import (
    VN_TZ,
    process_sepay_webhook,
    resolve_bank_event,
)
from resellerbot_studio.store.topups import create_topup


def _send_inputs(
    *,
    tx_id: int,
    amount: int,
    secret: str,
    account_number: str = "001234567890",
    content: str = "",
    now: datetime,
) -> tuple[bytes, str, str]:
    body = json.dumps(
        {
            "id": tx_id,
            "gateway": "VCB",
            "transactionDate": now.astimezone(VN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "accountNumber": account_number,
            "code": "",
            "content": content,
            "transferType": "in",
            "transferAmount": amount,
        }
    ).encode("utf-8")
    ts_str = str(int(now.timestamp()))
    sig = hmac.new(
        secret.encode("utf-8"), f"{ts_str}.".encode("utf-8") + body, hashlib.sha256
    ).hexdigest()
    return body, sig, ts_str


class BankReviewTests(IsolatedAsyncioTestCase):
    async def _setup(self, filename: str):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cipher = SecretCipher(generate_encryption_key())
        scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        secret = "whsec_review_test"

        async with sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            assert bot is not None
            bot.status = "active"
            session.add(UserPreference(bot_id=1, telegram_user_id=888001, language="vi"))
            await save_bank_settings(
                session,
                scope,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="VCB",
                account_number="001234567890",
                account_name="SHOP ONE",
                webhook_secret=secret,
                is_enabled=True,
                actor_user_id=1,
            )
        return sessions, cipher, scope, secret

    async def test_credit_unmatched_event_exact_amount_and_idempotent(self) -> None:
        sessions, cipher, scope, secret = await self._setup("review_credit.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        topup = await create_topup(
            sessions, scope, 888001, expected_vnd=100_000, request_key="req-rv-1", now=now
        )

        body, sig, ts = _send_inputs(
            tx_id=9001, amount=95_000, secret=secret, content=topup.full_code, now=now
        )
        outcome = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=body,
            signature_header=sig,
            timestamp_header=ts,
            now=now,
        )
        assert outcome.event_id is not None
        self.assertEqual(outcome.outcome, "needs_review")

        # Concurrent resolve attempts must credit exactly once.
        v1, v2 = await asyncio.gather(
            resolve_bank_event(
                sessions,
                scope,
                event_id=outcome.event_id,
                decision="credit",
                telegram_user_id=888001,
                reason="Verified transfer receipt",
                actor_user_id=1,
                idempotency_key="res-1",
                now=now,
            ),
            resolve_bank_event(
                sessions,
                scope,
                event_id=outcome.event_id,
                decision="credit",
                telegram_user_id=888001,
                reason="Verified transfer receipt",
                actor_user_id=1,
                idempotency_key="res-2",
                now=now,
            ),
        )
        self.assertEqual(v1.status, "credited")
        self.assertEqual(v2.status, "credited")

        async with sessions() as session:
            # Must credit exact event.amount_vnd (95_000), never expected_vnd (100_000).
            self.assertEqual(await get_balance(session, scope, 888001), 95_000)
            _, total = await list_entries(session, scope, 888001)
            self.assertEqual(total, 1)
            t_row = await session.get(WalletTopup, topup.topup_id)
            assert t_row is not None
            self.assertEqual(t_row.status, "paid")
            jobs = list((await session.scalars(select(StoreJob))).all())
            self.assertEqual(len(jobs), 1)
            audits = await list_store_audit(session, 1, entity_type="bank_event")
            self.assertEqual(len(audits), 1)

        # Trying to reject an already credited event raises 409 conflict.
        with self.assertRaises(BankEventConflictError):
            await resolve_bank_event(
                sessions,
                scope,
                event_id=outcome.event_id,
                decision="reject",
                telegram_user_id=None,
                reason="mistake",
                actor_user_id=1,
                idempotency_key="res-reject",
                now=now,
            )

    async def test_account_mismatch_cannot_be_credited_only_rejected(self) -> None:
        sessions, cipher, scope, secret = await self._setup("review_account_mismatch.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        body, sig, ts = _send_inputs(
            tx_id=9002,
            amount=50_000,
            secret=secret,
            account_number="999988887777",
            content="wrong acct",
            now=now,
        )
        outcome = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=body,
            signature_header=sig,
            timestamp_header=ts,
            now=now,
        )
        assert outcome.event_id is not None
        self.assertEqual(outcome.reason_code, "account_mismatch")

        with self.assertRaises(BankEventConflictError):
            await resolve_bank_event(
                sessions,
                scope,
                event_id=outcome.event_id,
                decision="credit",
                telegram_user_id=888001,
                reason="try force credit",
                actor_user_id=1,
                idempotency_key="force-1",
                now=now,
            )

        rejected = await resolve_bank_event(
            sessions,
            scope,
            event_id=outcome.event_id,
            decision="reject",
            telegram_user_id=None,
            reason="Wrong receiving account",
            actor_user_id=1,
            idempotency_key="rej-1",
            now=now,
        )
        self.assertEqual(rejected.status, "rejected")
        self.assertEqual(rejected.resolution_reason, "Wrong receiving account")

        async with sessions() as session:
            rows, total = await list_bank_events(session, scope, status="rejected")
            self.assertEqual(total, 1)
            self.assertEqual(rows[0].id, outcome.event_id)
            self.assertEqual(await get_balance(session, scope, 888001), 0)
