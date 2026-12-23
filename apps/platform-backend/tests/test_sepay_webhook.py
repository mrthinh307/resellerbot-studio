import asyncio
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

import httpx
from db_helpers import prepare_test_database
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.admin_api.banking import install_banking_routes
from resellerbot_studio.db.banking import save_bank_settings
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BankEvent, BotInstance, StoreJob, WalletTopup
from resellerbot_studio.db.wallets import get_balance, list_entries
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.sepay import (
    MAX_WEBHOOK_BODY_BYTES,
    VN_TZ,
    WebhookAuthError,
    process_sepay_webhook,
    verify_sepay_signature,
)
from resellerbot_studio.store.topups import create_topup


def _sign(raw_body: bytes, secret: str, ts: int, *, prefix: bool = False) -> tuple[str, str]:
    ts_str = str(ts)
    digest = hmac.new(
        secret.encode("utf-8"), f"{ts_str}.".encode("utf-8") + raw_body, hashlib.sha256
    ).hexdigest()
    return (f"sha256={digest}" if prefix else digest), ts_str


def _sepay_body(
    *,
    tx_id: int | str = 10001,
    transfer_type: str = "in",
    amount: int = 100_000,
    gateway: str = "Vietcombank",
    account_number: str = "001234567890",
    sub_account: str = "",
    code: str = "",
    content: str = "",
    transferred_at_utc: datetime,
) -> bytes:
    vn_dt = transferred_at_utc.astimezone(VN_TZ)
    payload = {
        "id": tx_id,
        "gateway": gateway,
        "transactionDate": vn_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "accountNumber": account_number,
        "subAccount": sub_account,
        "code": code,
        "content": content,
        "transferType": transfer_type,
        "transferAmount": amount,
    }
    return json.dumps(payload).encode("utf-8")


class SePayWebhookTests(IsolatedAsyncioTestCase):
    async def _setup(self, filename: str, *, bot_status: str = "active", set_secret: bool = True):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cipher = SecretCipher(generate_encryption_key())
        scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        webhook_secret = "whsec_test_sepay_key"

        async with sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            assert bot is not None
            bot.status = bot_status
            await save_bank_settings(
                session,
                scope,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="VCB",
                account_number="001234567890",
                account_name="SHOP ONE",
                webhook_secret=webhook_secret if set_secret else None,
                is_enabled=set_secret,
                actor_user_id=1,
            )
        return sessions, cipher, scope, webhook_secret

    def test_verify_signature_edge_cases(self) -> None:
        raw = b'{"id":1}'
        now_ts = 1_700_000_000
        sig, ts = _sign(raw, "sec", now_ts)
        self.assertTrue(
            verify_sepay_signature(
                raw, secret="sec", signature_header=sig, timestamp_header=ts, now_ts=now_ts
            )
        )
        sig_prefixed, ts_prefixed = _sign(raw, "sec", now_ts, prefix=True)
        self.assertTrue(
            verify_sepay_signature(
                raw,
                secret="sec",
                signature_header=sig_prefixed,
                timestamp_header=ts_prefixed,
                now_ts=now_ts,
            )
        )
        # 1-byte tamper
        self.assertFalse(
            verify_sepay_signature(
                b'{"id":2}', secret="sec", signature_header=sig, timestamp_header=ts, now_ts=now_ts
            )
        )
        # Stale timestamp (> 300s)
        self.assertFalse(
            verify_sepay_signature(
                raw,
                secret="sec",
                signature_header=sig,
                timestamp_header=ts,
                now_ts=now_ts + 301,
            )
        )
        # Blank secret / missing headers
        self.assertFalse(
            verify_sepay_signature(
                raw, secret="", signature_header=sig, timestamp_header=ts, now_ts=now_ts
            )
        )
        self.assertFalse(
            verify_sepay_signature(
                raw, secret="sec", signature_header=None, timestamp_header=ts, now_ts=now_ts
            )
        )

    async def test_auth_failures_create_zero_review_rows(self) -> None:
        sessions, cipher, _, secret = await self._setup("sepay_auth.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        body = _sepay_body(content="no code", transferred_at_utc=now)
        ts = int(now.timestamp())
        good_sig, good_ts = _sign(body, secret, ts)

        # Bad signature
        with self.assertRaises(WebhookAuthError):
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header="0" * 64,
                timestamp_header=good_ts,
                now=now,
            )
        # 1-byte body tamper
        with self.assertRaises(WebhookAuthError):
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body + b" ",
                signature_header=good_sig,
                timestamp_header=good_ts,
                now=now,
            )
        # Stale timestamp
        with self.assertRaises(WebhookAuthError):
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header=good_sig,
                timestamp_header=good_ts,
                now=now + timedelta(seconds=301),
            )
        # Unknown bot
        with self.assertRaises(WebhookAuthError):
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=999,
                raw_body=body,
                signature_header=good_sig,
                timestamp_header=good_ts,
                now=now,
            )

        async with sessions() as session:
            count = int(await session.scalar(select(func.count(BankEvent.id))) or 0)
            self.assertEqual(count, 0)

    async def test_missing_secret_raises_auth_error(self) -> None:
        sessions, cipher, _, _ = await self._setup("sepay_no_secret.db", set_secret=False)
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        body = _sepay_body(transferred_at_utc=now)
        sig, ts = _sign(body, "anything", int(now.timestamp()))
        with self.assertRaises(WebhookAuthError):
            await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header=sig,
                timestamp_header=ts,
                now=now,
            )

    async def test_exact_match_credits_once_marks_paid_and_enqueues_job(self) -> None:
        sessions, cipher, scope, secret = await self._setup("sepay_exact.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        user_id = 777001

        topup = await create_topup(
            sessions, scope, user_id, expected_vnd=100_000, request_key="topup-1", now=now
        )
        body = _sepay_body(
            tx_id=5001,
            amount=100_000,
            content=f"Chuyen khoan {topup.full_code.lower()}",
            transferred_at_utc=now + timedelta(minutes=2),
        )
        sig, ts = _sign(body, secret, int(now.timestamp()))

        # Fire two identical webhook deliveries concurrently.
        r1, r2 = await asyncio.gather(
            process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header=sig,
                timestamp_header=ts,
                now=now,
            ),
            process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header=sig,
                timestamp_header=ts,
                now=now,
            ),
        )
        outcomes = sorted([r1.outcome, r2.outcome])
        self.assertEqual(outcomes, ["credited", "duplicate"])

        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, user_id), 100_000)
            entries, total = await list_entries(session, scope, user_id)
            self.assertEqual(total, 1)
            self.assertEqual(entries[0].kind, "deposit")
            refreshed = await session.get(WalletTopup, topup.topup_id)
            assert refreshed is not None
            self.assertEqual(refreshed.status, "paid")
            self.assertIsNotNone(refreshed.paid_at)
            jobs = list((await session.scalars(select(StoreJob))).all())
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].kind, "telegram_notify_customer")
            self.assertTrue(jobs[0].ref_id.startswith("deposit:"))

    async def test_outgoing_ignored_and_payload_hash_anomaly(self) -> None:
        sessions, cipher, scope, secret = await self._setup("sepay_out_anomaly.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        topup = await create_topup(
            sessions, scope, 777002, expected_vnd=50_000, request_key="topup-a", now=now
        )

        # Outgoing ignored
        out_body = _sepay_body(
            tx_id=6001, transfer_type="out", amount=50_000, transferred_at_utc=now
        )
        sig, ts = _sign(out_body, secret, int(now.timestamp()))
        res_out = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=out_body,
            signature_header=sig,
            timestamp_header=ts,
            now=now,
        )
        self.assertEqual(res_out.outcome, "ignored_outgoing")

        # First incoming event goes to needs_review (wrong amount)
        b1 = _sepay_body(tx_id=6002, amount=40_000, content=topup.full_code, transferred_at_utc=now)
        s1, t1 = _sign(b1, secret, int(now.timestamp()))
        r1 = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=b1,
            signature_header=s1,
            timestamp_header=t1,
            now=now,
        )
        self.assertEqual(r1.outcome, "needs_review")
        self.assertEqual(r1.reason_code, "amount_mismatch")

        # Same tx_id with tampered amount -> anomaly, never credited
        b2 = _sepay_body(tx_id=6002, amount=50_000, content=topup.full_code, transferred_at_utc=now)
        s2, t2 = _sign(b2, secret, int(now.timestamp()))
        r2 = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=b2,
            signature_header=s2,
            timestamp_header=t2,
            now=now,
        )
        self.assertEqual(r2.outcome, "anomaly")
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, 777002), 0)

    async def test_mismatch_cases_go_to_needs_review_without_credit(self) -> None:
        sessions, cipher, scope, secret = await self._setup("sepay_review_cases.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        user_id = 777003
        t_valid = await create_topup(
            sessions, scope, user_id, expected_vnd=80_000, request_key="tv", now=now
        )
        t_other = await create_topup(
            sessions, scope, user_id, expected_vnd=90_000, request_key="to", now=now
        )

        cases = [
            (
                7001,
                _sepay_body(
                    tx_id=7001,
                    amount=80_000,
                    account_number="999999999",
                    content=t_valid.full_code,
                    transferred_at_utc=now,
                ),
                "account_mismatch",
            ),
            (
                7002,
                _sepay_body(
                    tx_id=7002, amount=80_000, content="hello world", transferred_at_utc=now
                ),
                "missing_code",
            ),
            (
                7003,
                _sepay_body(
                    tx_id=7003,
                    amount=80_000,
                    code=t_valid.full_code,
                    content=t_other.full_code,
                    transferred_at_utc=now,
                ),
                "ambiguous_code",
            ),
            (
                7004,
                _sepay_body(
                    tx_id=7004,
                    amount=70_000,
                    content=t_valid.full_code,
                    transferred_at_utc=now,
                ),
                "amount_mismatch",
            ),
            (
                7005,
                _sepay_body(
                    tx_id=7005,
                    amount=80_000,
                    content=t_valid.full_code,
                    transferred_at_utc=now + timedelta(minutes=31),
                ),
                "topup_expired",
            ),
        ]

        for _, body, expected_reason in cases:
            sig, ts = _sign(body, secret, int(now.timestamp()))
            res = await process_sepay_webhook(
                sessions,
                cipher,
                bot_id=1,
                raw_body=body,
                signature_header=sig,
                timestamp_header=ts,
                now=now,
            )
            self.assertEqual(res.outcome, "needs_review")
            self.assertEqual(res.reason_code, expected_reason)

        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, user_id), 0)

    async def test_paused_bot_records_needs_review(self) -> None:
        sessions, cipher, scope, secret = await self._setup("sepay_paused.db", bot_status="active")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        topup = await create_topup(
            sessions, scope, 777004, expected_vnd=60_000, request_key="tp", now=now
        )
        async with sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            assert bot is not None
            bot.status = "paused"

        body = _sepay_body(
            tx_id=8001, amount=60_000, content=topup.full_code, transferred_at_utc=now
        )
        sig, ts = _sign(body, secret, int(now.timestamp()))
        res = await process_sepay_webhook(
            sessions,
            cipher,
            bot_id=1,
            raw_body=body,
            signature_header=sig,
            timestamp_header=ts,
            now=now,
        )
        self.assertEqual(res.outcome, "needs_review")
        self.assertEqual(res.reason_code, "bot_not_active")
        async with sessions() as session:
            self.assertEqual(await get_balance(session, scope, 777004), 0)

    async def test_webhook_http_413_401_and_200(self) -> None:
        sessions, cipher, scope, secret = await self._setup("sepay_http.db")
        now = datetime.now(UTC)
        topup = await create_topup(
            sessions, scope, 777005, expected_vnd=120_000, request_key="http-1", now=now
        )
        async with sessions() as session:
            bot1 = await session.get(BotInstance, 1)
            assert bot1 is not None

        app = FastAPI()
        app.state.sessions = sessions
        app.state.cipher = cipher
        app.state.admin_auth = None

        async def fake_active_bot():
            return bot1

        async def fake_session(_request, _auth):
            return SimpleNamespace(user_id=1, role="super_admin", tenant_id=1)

        install_banking_routes(app, "/api/admin", fake_active_bot, resolve_session=fake_session)

        body = _sepay_body(
            tx_id=91001,
            amount=120_000,
            content=topup.full_code,
            transferred_at_utc=now,
        )
        sig, ts = _sign(body, secret, int(time.time()))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Oversized body -> 413
            r_big = await client.post(
                "/webhooks/bank/sepay/1",
                content=b"x" * (MAX_WEBHOOK_BODY_BYTES + 1),
                headers={"X-SePay-Signature": sig, "X-SePay-Timestamp": ts},
            )
            self.assertEqual(r_big.status_code, 413)

            # Invalid signature -> 401 and zero DB rows
            r_bad = await client.post(
                "/webhooks/bank/sepay/1",
                content=body,
                headers={"X-SePay-Signature": "0" * 64, "X-SePay-Timestamp": ts},
            )
            self.assertEqual(r_bad.status_code, 401)
            async with sessions() as session:
                self.assertEqual(
                    int(await session.scalar(select(func.count(BankEvent.id))) or 0), 0
                )

            # Valid signature -> 200 {"success": true} and credited once
            r_ok = await client.post(
                "/webhooks/bank/sepay/1",
                content=body,
                headers={"X-SePay-Signature": sig, "X-SePay-Timestamp": ts},
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json(), {"success": True})

            # Admin list endpoint returns string IDs/amounts
            r_list = await client.get("/api/admin/bots/1/bank-events?status=credited")
            self.assertEqual(r_list.status_code, 200)
            data = r_list.json()
            self.assertEqual(data["total"], 1)
            self.assertEqual(data["items"][0]["amount_vnd"], "120000")
            self.assertIsInstance(data["items"][0]["id"], str)
