from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotBankSetting, BotInstance, StoreJob, WalletTopup
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.db.wallets import get_balance, post_entry
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers

TEST_KEY = generate_encryption_key()
CUSTOMER = 3003


def _msg_update(
    text: str,
    *,
    user_id: int = CUSTOMER,
    message_id: int = 10,
    reply_to_id: int | None = None,
    reply_to_text: str | None = None,
) -> dict:
    msg: dict = {
        "message_id": message_id,
        "date": 1760000000,
        "chat": {"id": user_id, "type": "private"},
        "from": {"id": user_id, "is_bot": False, "first_name": "WalletUser"},
        "text": text,
    }
    if text.startswith("/"):
        cmd = text.split()[0]
        msg["entities"] = [{"offset": 0, "length": len(cmd), "type": "bot_command"}]
    if reply_to_id is not None:
        msg["reply_to_message"] = {
            "message_id": reply_to_id,
            "date": 1760000000,
            "chat": {"id": user_id, "type": "private"},
            "from": {"id": 999, "is_bot": True, "first_name": "ShopBot"},
            "text": reply_to_text or "Prompt",
        }
    return {"update_id": message_id, "message": msg}


def _cb_update(data: str, *, user_id: int = CUSTOMER, message_id: int = 1) -> dict:
    return {
        "update_id": message_id,
        "callback_query": {
            "id": f"cb-{message_id}",
            "from": {"id": user_id, "is_bot": False, "first_name": "WalletUser"},
            "chat_instance": "chat-w",
            "data": data,
            "message": {
                "message_id": message_id,
                "date": 1760000000,
                "chat": {"id": user_id, "type": "private"},
                "text": "Wallet",
            },
        },
    }


def _buttons(method: SendMessage | EditMessageText | SendPhoto) -> dict[str, str]:
    markup = method.reply_markup
    if markup is None:
        return {}
    return {
        btn.text: btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data
    }


class TelegramWalletTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        url = await prepare_test_database(self, "tg_wallet.db")
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        self.cipher = SecretCipher(TEST_KEY)
        self.scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="system")
        self.next_msg_id = 100
        self.next_update_id = 1

        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.status = "active"
            bot.enabled_modules = ["store"]
            session.add(
                BotBankSetting(
                    bot_id=1,
                    provider="sepay",
                    environment="test",
                    bank_code="VCB",
                    account_number="0123456789",
                    account_name="CONG TY TEST",
                    normalized_account="VCB:0123456789",
                    webhook_secret_encrypted=self.cipher.encrypt("wh-secret"),
                    is_enabled=True,
                )
            )
            for idx in range(1, 11):
                await post_entry(
                    session,
                    self.scope,
                    CUSTOMER,
                    kind="deposit",
                    delta_vnd=10_000,
                    idempotency_key=f"seed:w:{idx}",
                    ref_type="seed",
                    ref_id=str(idx),
                    actor_kind="system",
                    actor_id="seed",
                    reason=f"Topup {idx}",
                )

        self.users = UserRepository(self.sessions, bot_id=1)
        await self.users.set_language(CUSTOMER, "vi")
        self.dispatcher = create_dispatcher(
            session_factory=self.sessions,
            cipher=self.cipher,
            context_loader=DatabaseBotContextLoader(self.sessions, usd_to_vnd_rate=25_000),
        )
        self.bot = await self.enterAsyncContext(Bot("123:test"))

    async def _feed(self, update: dict) -> list[object]:
        self.next_update_id += 1
        update = {**update, "update_id": self.next_update_id}
        captured: list[object] = []

        def _fake_call(method, **kwargs):
            captured.append(method)
            if isinstance(method, SendMessage):
                self.next_msg_id += 1
                return {
                    "message_id": self.next_msg_id,
                    "date": 1760000000,
                    "chat": {"id": method.chat_id, "type": "private"},
                    "text": method.text,
                }
            if isinstance(method, SendPhoto):
                self.next_msg_id += 1
                return {
                    "message_id": self.next_msg_id,
                    "date": 1760000000,
                    "chat": {"id": method.chat_id, "type": "private"},
                    "caption": method.caption,
                    "photo": [
                        {
                            "file_id": "qr-file-1",
                            "file_unique_id": "qr-uniq-1",
                            "width": 500,
                            "height": 500,
                        }
                    ],
                }
            if isinstance(method, EditMessageText):
                return {
                    "message_id": method.message_id,
                    "date": 1760000000,
                    "chat": {"id": method.chat_id, "type": "private"},
                    "text": method.text,
                }
            return True

        with patch.object(Bot, "__call__", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = _fake_call
            await self.dispatcher.feed_raw_update(self.bot, update)
        return captured

    async def test_wallet_shows_balance_deposit_code_and_paginated_history(self) -> None:
        reqs = await self._feed(_msg_update("/wallet"))
        wallet_msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("100.000 VND", wallet_msg.text)
        btns = _buttons(wallet_msg)
        hist_cb = next(v for v in btns.values() if v.startswith("wl:hist:"))

        # Page 0 (8 entries)
        reqs = await self._feed(_cb_update(hist_cb))
        h0 = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIn("Topup 10", h0.text)
        next_cb = next(v for v in _buttons(h0).values() if v == "wl:hist:1")

        # Page 1 (2 entries)
        reqs = await self._feed(_cb_update(next_cb))
        h1 = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIn("Topup 1", h1.text)
        self.assertIn("Topup 2", h1.text)

    async def test_topup_creates_np_code_without_credit_button_and_rejects_invalid_amount(
        self,
    ) -> None:
        reqs = await self._feed(_cb_update("menu:wallet"))
        wallet_screen = next(r for r in reqs if isinstance(r, EditMessageText))
        topup_cb = next(v for v in _buttons(wallet_screen).values() if v == "wl:topup")

        reqs = await self._feed(_cb_update(topup_cb))
        prompt = next(r for r in reqs if isinstance(r, SendMessage))
        prompt_id = self.next_msg_id

        # Invalid amount rejected
        reqs = await self._feed(
            _msg_update(
                "-5000",
                message_id=20,
                reply_to_id=prompt_id,
                reply_to_text=prompt.text,
            )
        )
        err = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("số nguyên dương", err.text.lower())

        # Valid amount creates NP... topup with NO "I transferred" button
        reqs = await self._feed(
            _msg_update(
                "50.000",
                message_id=21,
                reply_to_id=prompt_id,
                reply_to_text=prompt.text,
            )
        )
        instr = next(r for r in reqs if isinstance(r, SendPhoto))
        self.assertIn("https://qr.sepay.vn/img?", str(instr.photo))
        self.assertIn("acc=0123456789", str(instr.photo))
        self.assertIn("bank=VCB", str(instr.photo))
        self.assertIn("amount=50000", str(instr.photo))
        self.assertIn("des=NP", str(instr.photo))
        self.assertIn("🏛 Ngân hàng: VCB", instr.caption)
        self.assertIn("💳 Số tài khoản: <code>0123456789</code>", instr.caption)
        self.assertIn("💰 Số tiền chính xác: <b>50.000 VND</b>", instr.caption)
        self.assertIn("📌 Nội dung chuyển khoản: <code>NP", instr.caption)
        self.assertIn("📊 Trạng thái: Pending ⏳", instr.caption)
        self.assertIn("⏱ Hết hạn sau ", instr.caption)
        self.assertIn(" phút", instr.caption)
        self.assertIn("✅ Số dư sẽ được tự động cộng", instr.caption)
        self.assertNotIn("UTC", instr.caption)
        self.assertNotIn("Chủ tài khoản", instr.caption)
        self.assertNotIn("CONG TY TEST", instr.caption)
        labels_lower = " ".join(_buttons(instr).keys()).lower()
        self.assertNotIn("đã chuyển", labels_lower)
        self.assertNotIn("transferred", labels_lower)

        # Balance unchanged
        async with self.sessions() as session:
            self.assertEqual(await get_balance(session, self.scope, CUSTOMER), 100_000)
            topup = await session.scalar(select(WalletTopup))
            self.assertIsNotNone(topup)
            self.assertTrue(topup.full_code.startswith("NP"))
            self.assertEqual(topup.expected_vnd, 50_000)

        # Check status works and keeps balance unchanged
        chk_cb = next(v for v in _buttons(instr).values() if v.startswith("wl:chk:"))
        reqs = await self._feed(_cb_update(chk_cb))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)
        self.assertIn("Pending ⏳", alert.text)

    async def test_disabled_store_blocks_topup_but_allows_viewing_wallet(self) -> None:
        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.enabled_modules = []

        reqs = await self._feed(_msg_update("/wallet", message_id=50))
        wallet_msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("100.000 VND", wallet_msg.text)

        reqs = await self._feed(_cb_update("wl:hist:0"))
        hist_msg = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIn("Topup 10", hist_msg.text)

        reqs = await self._feed(_cb_update("wl:topup"))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)

    async def test_topup_expiry_marks_expired_and_notifies_customer(self) -> None:
        reqs = await self._feed(_cb_update("menu:wallet"))
        wallet_screen = next(r for r in reqs if isinstance(r, EditMessageText))
        topup_cb = next(v for v in _buttons(wallet_screen).values() if v == "wl:topup")
        reqs = await self._feed(_cb_update(topup_cb))
        prompt = next(r for r in reqs if isinstance(r, SendMessage))
        prompt_id = self.next_msg_id

        await self._feed(
            _msg_update(
                "50000",
                message_id=90,
                reply_to_id=prompt_id,
                reply_to_text=prompt.text,
            )
        )

        # Backdate topup and expiry job so worker executes immediately.
        now = datetime.now(UTC)
        async with self.sessions.begin() as session:
            topup = await session.scalar(select(WalletTopup))
            assert topup is not None
            code = topup.full_code
            topup.created_at = now - timedelta(minutes=31)
            topup.expires_at = now - timedelta(minutes=1)
            job = await session.scalar(select(StoreJob).where(StoreJob.kind == "topup_expire"))
            assert job is not None
            job.available_at = now - timedelta(seconds=5)

        sent_texts: list[str] = []

        class _FakeSender:
            async def send_message(
                self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
            ) -> None:
                del parse_mode
                sent_texts.append(text)

        worker = StoreJobWorker(self.sessions, bot_id=1)
        register_store_job_handlers(
            worker, self.sessions, self.cipher, telegram_sender=_FakeSender()
        )
        for _ in range(4):
            if await worker.run_once() == 0:
                break

        async with self.sessions() as session:
            refreshed = await session.scalar(select(WalletTopup))
            assert refreshed is not None
            self.assertEqual(refreshed.status, "expired")

        self.assertEqual(
            sent_texts,
            [f"⏳ Yêu cầu nạp ví {code} đã quá 30 phút chưa thanh toán và đã bị hủy."],
        )
