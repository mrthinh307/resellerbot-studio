import asyncio
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from aiogram.types import Chat, Message, PhotoSize
from db_helpers import prepare_test_database
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.keyboards import product_buy_keyboard
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import import_items
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BotBankSetting,
    BotInstance,
    BotSetting,
    CatalogCategory,
    CatalogProduct,
    CheckoutSession,
    Order,
    StoreJob,
    SupplierSource,
    WalletTopup,
)
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.db.wallets import get_balance, post_entry
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.sepay import process_sepay_webhook
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers

TEST_KEY = generate_encryption_key()
CUSTOMER = 1001
OTHER_USER = 2002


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
        "from": {"id": user_id, "is_bot": False, "first_name": "Buyer"},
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


def _cb_update(
    data: str,
    *,
    user_id: int = CUSTOMER,
    message_id: int = 1,
    callback_id: str = "cb-1",
) -> dict:
    return {
        "update_id": message_id,
        "callback_query": {
            "id": callback_id,
            "from": {"id": user_id, "is_bot": False, "first_name": "Buyer"},
            "chat_instance": "chat-1",
            "data": data,
            "message": {
                "message_id": message_id,
                "date": 1760000000,
                "chat": {"id": user_id, "type": "private"},
                "text": "Screen",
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


class TelegramCheckoutTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        url = await prepare_test_database(self, "tg_checkout.db")
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        self.cipher = SecretCipher(TEST_KEY)
        self.scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="system")
        self.next_msg_id = 500
        self.next_update_id = 1

        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.status = "active"
            bot.enabled_modules = ["store"]
            bot.owner_telegram_id = 9001

            setting = await session.get(BotSetting, 1)
            if setting is None:
                setting = BotSetting(bot_id=1)
                session.add(setting)
            setting.base_currency = "locale_default"
            session.add(
                BotBankSetting(
                    bot_id=1,
                    provider="sepay",
                    environment="test",
                    bank_code="MB",
                    account_number="0987654321",
                    account_name="TEST SHOP",
                    normalized_account="MB:0987654321",
                    webhook_secret_encrypted=self.cipher.encrypt("sepay-test-secret"),
                    is_enabled=True,
                )
            )

            cat = CatalogCategory(
                bot_id=1,
                id=1,
                name_vi="Tài khoản",
                name_en="Accounts",
                is_visible=True,
            )
            session.add(cat)
            await session.flush()

            self.manual_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Gói Email",
                name_en="Email Plan",
                description_vi="Nâng cấp theo email",
                description_en="Upgrade by email",
                price_vnd=50_000,
                fulfillment_mode="manual",
                purchase_requirements={"requires_customer_email": True},
                is_visible=True,
            )
            self.inv_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Key phần mềm",
                name_en="License Key",
                description_vi="Giao tự động",
                description_en="Instant delivery",
                price_vnd=25_000,
                fulfillment_mode="inventory",
                is_visible=True,
            )
            self.unconf_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Chưa cấu hình",
                name_en="Unconfigured Item",
                price_vnd=10_000,
                fulfillment_mode="unconfigured",
                is_visible=True,
            )
            internal_src = SupplierSource(
                bot_id=1,
                name="Legacy Internal",
                provider_type="internal_source_v1",
                api_url="https://example.invalid",
                api_key_encrypted=self.cipher.encrypt("dummy"),
                status="connected",
            )
            canboso_src = SupplierSource(
                bot_id=1,
                name="Canboso Test",
                provider_type="canboso_v2",
                api_url="https://canboso.invalid",
                api_key_encrypted=self.cipher.encrypt("cb-dummy"),
                status="connected",
            )
            session.add_all(
                [self.manual_prod, self.inv_prod, self.unconf_prod, internal_src, canboso_src]
            )
            await session.flush()

            self.internal_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Nguồn nội bộ",
                name_en="Internal Product",
                price_vnd=30_000,
                fulfillment_mode="supplier",
                source_id=internal_src.id,
                external_product_id="ext-1",
                is_visible=True,
            )
            self.slot_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Slot Gemini Pro",
                name_en="Gemini Pro Slot",
                description_vi="Mời vào family",
                description_en="Family invite",
                price_vnd=120_000,
                fulfillment_mode="supplier",
                source_id=canboso_src.id,
                external_product_id="cb-slot-1",
                external_product_type="slot",
                purchase_requirements={"customerEmail": True, "quantityFixed": 1},
                stock_quantity=6,
                is_visible=True,
            )
            self.upgrade_prod = CatalogProduct(
                bot_id=1,
                category_id=1,
                name_vi="Nâng cấp ChatGPT Plus",
                name_en="Upgrade ChatGPT Plus",
                description_vi="Nâng cấp trực tiếp",
                description_en="Direct upgrade",
                price_vnd=80_000,
                fulfillment_mode="supplier",
                source_id=canboso_src.id,
                external_product_id="cb-upg-1",
                external_product_type="upgrade_account",
                purchase_requirements={"customerAccounts": True},
                stock_quantity=10,
                is_visible=True,
            )
            session.add_all([self.internal_prod, self.slot_prod, self.upgrade_prod])
            await session.flush()

            self.manual_id = self.manual_prod.id
            self.inv_id = self.inv_prod.id
            self.unconf_id = self.unconf_prod.id
            self.internal_id = self.internal_prod.id
            self.slot_id = self.slot_prod.id
            self.upgrade_id = self.upgrade_prod.id

            await post_entry(
                session,
                self.scope,
                CUSTOMER,
                kind="deposit",
                delta_vnd=200_000,
                idempotency_key="seed:dep:1",
                ref_type="seed",
                ref_id="1",
                actor_kind="system",
                actor_id="seed",
                reason="seed",
            )
            await post_entry(
                session,
                self.scope,
                OTHER_USER,
                kind="deposit",
                delta_vnd=200_000,
                idempotency_key="seed:dep:2",
                ref_type="seed",
                ref_id="2",
                actor_kind="system",
                actor_id="seed",
                reason="seed",
            )

        await import_items(
            self.sessions,
            self.cipher,
            TEST_KEY,
            self.scope,
            product_id=self.inv_id,
            batch_key="b1",
            lines=["KEY-1", "KEY-2", "KEY-3"],
            unit_cost_vnd=10_000,
        )

        self.users = UserRepository(self.sessions, bot_id=1)
        await self.users.set_language(CUSTOMER, "vi")
        await self.users.set_language(OTHER_USER, "vi")

        self.dispatcher = create_dispatcher(
            session_factory=self.sessions,
            cipher=self.cipher,
            context_loader=DatabaseBotContextLoader(self.sessions, usd_to_vnd_rate=25_000),
        )
        self.bot = await self.enterAsyncContext(Bot("123:test"))
        self._captured: list[object] = []
        self._fail_photo = False
        self._mock_call = self.enterContext(patch.object(Bot, "__call__", new_callable=AsyncMock))
        self._mock_call.side_effect = self._fake_telegram_call

    def _fake_telegram_call(self, method, **kwargs):
        self._captured.append(method)
        if isinstance(method, SendPhoto):
            if self._fail_photo:
                raise TelegramNetworkError(method, "photo unavailable")
            self.next_msg_id += 1
            return Message(
                message_id=self.next_msg_id,
                date=1760000000,
                chat=Chat(id=method.chat_id, type="private"),
                caption=method.caption,
                photo=[PhotoSize(file_id="qr-1", file_unique_id="qr-u1", width=500, height=500)],
            )
        if isinstance(method, SendMessage):
            self.next_msg_id += 1
            return Message(
                message_id=self.next_msg_id,
                date=1760000000,
                chat=Chat(id=method.chat_id, type="private"),
                text=method.text,
            )
        if isinstance(method, EditMessageText):
            return Message(
                message_id=method.message_id,
                date=1760000000,
                chat=Chat(id=method.chat_id, type="private"),
                text=method.text,
            )
        return True

    async def _feed(self, update: dict) -> list[object]:
        self.next_update_id += 1
        update = {**update, "update_id": self.next_update_id}
        start = len(self._captured)
        await self.dispatcher.feed_raw_update(self.bot, update)
        return self._captured[start:]

    def _sign_sepay(self, payload: dict) -> tuple[bytes, str, str]:
        raw = json.dumps(payload).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(b"sepay-test-secret", f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
        return raw, sig, ts

    async def test_restock_buy_opens_catalog_details_and_accepts_plain_text(self) -> None:
        for pid, prompt, answer, qty in (
            (self.inv_id, "nhập số lượng muốn mua (1-3)", "2", 2),
            (self.slot_id, "nhập email để nhận slot", "buyer@example.com", 1),
            (self.upgrade_id, "mỗi dòng 1 tài khoản", "one@example.com\ntwo@example.com", 2),
        ):
            with self.subTest(product_id=pid):
                button = product_buy_keyboard("vi", pid).inline_keyboard[0][0]
                self.assertEqual(button.text, "🛒 Mua ngay")
                self.assertEqual(button.callback_data, f"catalog:p:{pid}:0:0")
                for data in (button.callback_data, f"co:start:{pid}"):
                    requests = await self._feed(_cb_update(data))
                    [detail] = [r for r in requests if isinstance(r, SendMessage)]
                    self.assertIn("<blockquote>", detail.text)
                    self.assertIn(prompt, detail.text)
                    self.assertIsNone(detail.reply_markup)
                    replies = await self._feed(_msg_update(answer))
                    [confirm] = [r for r in replies if isinstance(r, SendMessage)]
                    self.assertIn("Xác nhận đơn hàng", confirm.text)
                    self.assertIn(f"Số lượng: {qty}", confirm.text)

    async def test_old_quantity_buttons_cannot_skip_text_input(self) -> None:
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        async with self.sessions() as session:
            draft_id = await session.scalar(select(CheckoutSession.id))
        for data in (f"co:q:{draft_id}:2", f"co:next:{draft_id}"):
            [alert] = await self._feed(_cb_update(data))
            self.assertIsInstance(alert, AnswerCallbackQuery)
            self.assertTrue(alert.show_alert)
        async with self.sessions() as session:
            draft = await session.get(CheckoutSession, draft_id)
            self.assertEqual((draft.step, draft.quantity), ("quantity", 1))

    async def test_buy_qty_email_plain_text_confirm_and_double_click_replay(self) -> None:
        # Product tap sends single HTML detail message with blockquote, stock, sold & qty prompt
        reqs = await self._feed(_cb_update(f"catalog:p:{self.manual_id}:0:0"))
        detail = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertEqual(detail.parse_mode, "HTML")
        self.assertIn("<blockquote>", detail.text)
        self.assertIn("Đã bán: 0", detail.text)
        self.assertIn("Vui lòng nhập số lượng muốn mua (1-100):", detail.text)
        self.assertIsNone(detail.reply_markup)

        # Invalid quantity replies with range hint and keeps draft open
        reqs = await self._feed(_msg_update("0", message_id=29))
        bad_qty = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("1 đến 100", bad_qty.text)

        # Plain-text quantity "2" (no reply-quote!) -> email prompt
        reqs = await self._feed(_msg_update("2", message_id=30))
        prompt_msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("email", prompt_msg.text.lower())

        # Invalid email rejected and re-prompted
        reqs = await self._feed(_msg_update("not-an-email", message_id=31))
        self.assertTrue(any(isinstance(r, SendMessage) for r in reqs))

        # Valid plain-text email -> confirmation summary with wallet balance & 2 stacked buttons
        reqs = await self._feed(_msg_update("alice@example.com", message_id=32))
        confirm_msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("Xác nhận đơn hàng", confirm_msg.text)
        self.assertIn("100.000 VND", confirm_msg.text)
        self.assertIn("Số dư ví hiện tại: 200.000 VND", confirm_msg.text)
        self.assertIn("al***@example.com", confirm_msg.text)
        self.assertNotIn("alice@example.com", confirm_msg.text)
        rows = confirm_msg.reply_markup.inline_keyboard
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]), 1)
        self.assertEqual(len(rows[1]), 1)
        self.assertEqual(rows[0][0].text, "💰 Thanh toán qua ví")
        self.assertEqual(rows[1][0].text, "💵 Thanh toán ngay")
        ok_cb = rows[0][0].callback_data

        # Foreign user tapping Confirm is rejected without creating an order
        reqs = await self._feed(_cb_update(ok_cb, user_id=OTHER_USER, callback_id="foreign"))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)
        async with self.sessions() as session:
            self.assertEqual(await session.scalar(select(func.count(Order.id))), 0)

        # Double-click confirm returns the EXACT same order and debits once
        before_confirm = len(self._captured)
        await asyncio.gather(
            self._feed(_cb_update(ok_cb, callback_id="ok-1")),
            self._feed(_cb_update(ok_cb, callback_id="ok-2")),
        )
        confirm_edits = [
            r
            for r in self._captured[before_confirm:]
            if isinstance(r, (SendMessage, EditMessageText))
        ]
        self.assertEqual(len(confirm_edits), 2)
        async with self.sessions() as session:
            orders = list((await session.scalars(select(Order))).all())
            self.assertEqual(len(orders), 1)
            order = orders[0]
            self.assertEqual(order.total_vnd, 100_000)
            self.assertEqual(order.quantity, 2)
            for edit_msg in confirm_edits:
                self.assertIn(order.order_code, edit_msg.text)

    async def test_quick_menu_button_not_swallowed_during_quantity_input(self) -> None:
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        # Tapping bottom quick keyboard label "Sản phẩm" routes to catalog, not invalid qty
        reqs = await self._feed(_msg_update("🛒 Sản phẩm", message_id=40))
        replies = [r for r in reqs if isinstance(r, SendMessage)]
        self.assertTrue(replies)
        self.assertNotIn("Số lượng không hợp lệ", replies[0].text)

    async def test_pay_now_sends_qr_and_auto_buys_on_sepay_webhook(self) -> None:
        reqs = await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        detail = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("(1-3):", detail.text)
        reqs = await self._feed(_msg_update("2", message_id=60))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        paynow_cb = confirm.reply_markup.inline_keyboard[1][0].callback_data
        self.assertTrue(paynow_cb.startswith("co:paynow:"))

        # First tap sends SePay QR photo
        reqs = await self._feed(_cb_update(paynow_cb, callback_id="pn-1"))
        qr_msg = next(r for r in reqs if isinstance(r, SendPhoto))
        self.assertIn("https://qr.sepay.vn/img?", str(qr_msg.photo))
        self.assertIn("amount=50000", str(qr_msg.photo))
        self.assertIn("<code>NP", qr_msg.caption)

        # Extract generated NP... memo code
        marker = qr_msg.caption.split("<code>", 2)[2]
        code = marker.split("</code>", 1)[0]

        # Second tap replays same code cleanly, and photo failure falls back to text
        self._fail_photo = True
        reqs = await self._feed(_cb_update(paynow_cb, callback_id="pn-2"))
        fallback_msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn(code, fallback_msg.text)
        self._fail_photo = False

        # Check status popup for pay-now QR includes product line
        chk_cb = qr_msg.reply_markup.inline_keyboard[0][0].callback_data
        chk_reqs = await self._feed(_cb_update(chk_cb, callback_id="pn-chk"))
        chk_alert = next(r for r in chk_reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(chk_alert.show_alert)
        self.assertIn(f"📌 Mã: {code}", chk_alert.text)
        self.assertIn("🛍 Sản phẩm: Key phần mềm × 2", chk_alert.text)

        # Configure support handle in BotSetting and verify payment confirmation includes it
        async with self.sessions.begin() as session:
            setting = await session.get(BotSetting, 1)
            assert setting is not None
            setting.telegram_support = "@shop_admin"

        # Send SePay webhook for exact 50,000 VND
        raw, sig, ts = self._sign_sepay(
            {
                "id": 90001,
                "gateway": "MB",
                "transactionDate": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
                "accountNumber": "0987654321",
                "code": code,
                "content": f"CK {code}",
                "transferType": "in",
                "transferAmount": 50_000,
                "referenceCode": "FT90001",
            }
        )
        outcome = await process_sepay_webhook(
            self.sessions,
            self.cipher,
            bot_id=1,
            raw_body=raw,
            signature_header=sig,
            timestamp_header=ts,
        )
        self.assertEqual(outcome.outcome, "credited")

        # Run worker: checkout_auto_pay -> inventory_deliver -> telegram_deliver + notify
        sent_texts: list[tuple[int, int, str]] = []

        class _FakeSender:
            async def send_message(
                self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
            ) -> None:
                del parse_mode
                sent_texts.append((bot_id, chat_id, text))

        worker = StoreJobWorker(self.sessions, bot_id=1)
        register_store_job_handlers(
            worker, self.sessions, self.cipher, telegram_sender=_FakeSender()
        )
        for _ in range(5):
            if await worker.run_once() == 0:
                break

        async with self.sessions() as session:
            orders = list((await session.scalars(select(Order))).all())
            self.assertEqual(len(orders), 1)
            self.assertEqual(orders[0].total_vnd, 50_000)
            self.assertEqual(orders[0].status, "completed")
            # Initial 200k + 50k transfer - 50k order = 200k
            self.assertEqual(await get_balance(session, self.scope, CUSTOMER), 200_000)
        self.assertTrue(
            any("Đơn hàng" in t[2] and orders[0].order_code in t[2] for t in sent_texts)
        )
        paynow_msg = next(
            t[2] for t in sent_texts if t[1] == CUSTOMER and "Thanh toán thành công" in t[2]
        )
        self.assertIn("@shop_admin", paynow_msg)
        self.assertNotIn("[", paynow_msg.splitlines()[0])

    async def test_pay_now_fallback_keeps_deposit_when_out_of_stock(self) -> None:
        reqs = await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        self.assertIn("Tồn kho: 3", next(r for r in reqs if isinstance(r, SendMessage)).text)
        reqs = await self._feed(_msg_update("3", message_id=70))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        paynow_cb = confirm.reply_markup.inline_keyboard[1][0].callback_data
        reqs = await self._feed(_cb_update(paynow_cb, callback_id="pn-fb"))
        qr_msg = next(r for r in reqs if isinstance(r, SendPhoto))
        code = qr_msg.caption.split("<code>", 2)[2].split("</code>", 1)[0]

        # Another buyer drains inventory before bank transfer settles
        async with self.sessions.begin() as session:
            from resellerbot_studio.db.models import InventoryItem

            item = await session.scalar(select(InventoryItem).limit(1))
            await session.delete(item)

        raw, sig, ts = self._sign_sepay(
            {
                "id": 90002,
                "gateway": "MB",
                "transactionDate": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
                "accountNumber": "0987654321",
                "code": code,
                "content": f"CK {code}",
                "transferType": "in",
                "transferAmount": 75_000,
                "referenceCode": "FT90002",
            }
        )
        await process_sepay_webhook(
            self.sessions,
            self.cipher,
            bot_id=1,
            raw_body=raw,
            signature_header=sig,
            timestamp_header=ts,
        )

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
            self.assertEqual(await session.scalar(select(func.count(Order.id))), 0)
            # Deposit kept safely in wallet: 200k + 75k = 275k
            self.assertEqual(await get_balance(session, self.scope, CUSTOMER), 275_000)
        self.assertTrue(any("cộng an toàn vào ví" in text for text in sent_texts))

    async def test_english_usd_display_includes_charged_vnd(self) -> None:
        await self.users.set_language(CUSTOMER, "en")
        reqs = await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        detail = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("$1.00 (25,000 VND)", detail.text)
        self.assertIn("Please enter the quantity you want to buy (1-3):", detail.text)
        reqs = await self._feed(_msg_update("1", message_id=45))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("$1.00 (25,000 VND)", confirm.text)
        self.assertIn("Pay with wallet", confirm.reply_markup.inline_keyboard[0][0].text)
        self.assertIn("Pay now", confirm.reply_markup.inline_keyboard[1][0].text)

    async def test_expired_quote_and_repriced_product_blocked(self) -> None:
        # Start inventory checkout directly from product tap
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        reqs = await self._feed(_msg_update("1", message_id=50))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        ok_cb = confirm.reply_markup.inline_keyboard[0][0].callback_data

        # Expire session in DB
        async with self.sessions.begin() as session:
            cs = await session.scalar(select(CheckoutSession))
            cs.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        reqs = await self._feed(_cb_update(ok_cb))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)

        # Repriced product
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        reqs = await self._feed(_msg_update("1", message_id=51))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        ok_cb = confirm.reply_markup.inline_keyboard[0][0].callback_data

        async with self.sessions.begin() as session:
            prod = await session.get(CatalogProduct, self.inv_id)
            prod.price_vnd = 40_000
        reqs = await self._feed(_cb_update(ok_cb))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)
        self.assertIn("giá", alert.text.lower())

    async def test_unconfigured_and_internal_source_v1_blocked(self) -> None:
        for pid in (self.unconf_id, self.internal_id):
            reqs = await self._feed(_cb_update(f"catalog:p:{pid}:0:0"))
            detail = next(r for r in reqs if isinstance(r, SendMessage))
            self.assertIsNone(detail.reply_markup)
            self.assertNotIn("Vui lòng nhập số lượng", detail.text)
            reqs = await self._feed(_cb_update(f"co:start:{pid}"))
            alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
            self.assertTrue(alert.show_alert)

    async def test_cancel_command_cancels_active_checkout_draft(self) -> None:
        await self._feed(_cb_update(f"catalog:p:{self.manual_id}:0:0"))
        reqs = await self._feed(_msg_update("/cancel", message_id=99))
        msg = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("hủy", msg.text.lower())
        async with self.sessions() as session:
            cs = await session.scalar(select(CheckoutSession))
            self.assertEqual(cs.status, "cancelled")
            raw_json = json.dumps(cs.requirements_json)
            self.assertIn("email", raw_json)

    async def test_canboso_slot_prompts_email_directly_without_quantity_step(self) -> None:
        reqs = await self._feed(_cb_update(f"catalog:p:{self.slot_id}:0:0"))
        detail = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("Vui lòng nhập email để nhận slot", detail.text)
        self.assertNotIn("chưa được hỗ trợ", detail.text)
        self.assertNotIn("nhập số lượng", detail.text.lower())

        reqs = await self._feed(_msg_update("slotbuyer@gmail.com", message_id=120))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("Xác nhận đơn hàng", confirm.text)
        self.assertIn("Số lượng: 1", confirm.text)
        self.assertIn("120.000 VND", confirm.text)
        self.assertIn("sl***@gmail.com", confirm.text)
        self.assertEqual(len(confirm.reply_markup.inline_keyboard), 2)

    async def test_canboso_upgrade_account_auto_calculates_quantity_from_lines(self) -> None:
        reqs = await self._feed(_cb_update(f"catalog:p:{self.upgrade_id}:0:0"))
        detail = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("mỗi dòng 1 tài khoản", detail.text)
        self.assertIn("tối đa 10", detail.text)
        self.assertNotIn("chưa được hỗ trợ", detail.text)

        reqs = await self._feed(_msg_update("user1@gmail.com\nuser2@gmail.com", message_id=130))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("Xác nhận đơn hàng", confirm.text)
        self.assertIn("Số lượng: 2", confirm.text)
        self.assertIn("160.000 VND", confirm.text)
        self.assertIn("Số dư ví hiện tại: 200.000 VND", confirm.text)
        self.assertEqual(len(confirm.reply_markup.inline_keyboard), 2)

    async def test_paynow_expiry_notifies_and_blocks_late_autopay(self) -> None:
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        reqs = await self._feed(_msg_update("1", message_id=140))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        paynow_cb = confirm.reply_markup.inline_keyboard[1][0].callback_data
        await self._feed(_cb_update(paynow_cb, message_id=141))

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
            cs = await session.scalar(select(CheckoutSession))
            assert refreshed is not None and cs is not None
            self.assertEqual(refreshed.status, "expired")
            self.assertEqual(cs.status, "expired")

        self.assertEqual(
            sent_texts,
            [f"⏳ Đơn hàng {code} đã quá 30 phút chưa thanh toán và đã bị hủy."],
        )

        # A late SePay transfer must route to needs_review instead of auto-crediting.
        raw, sig, ts = self._sign_sepay(
            {
                "id": 999901,
                "gateway": "MB",
                "transactionDate": now.strftime("%Y-%m-%d %H:%M:%S"),
                "accountNumber": "0987654321",
                "code": code,
                "content": f"CK {code}",
                "transferType": "in",
                "transferAmount": 25_000,
                "referenceCode": "FT999901",
            }
        )
        outcome = await process_sepay_webhook(
            self.sessions,
            self.cipher,
            bot_id=1,
            raw_body=raw,
            signature_header=sig,
            timestamp_header=ts,
        )
        self.assertEqual(outcome.outcome, "needs_review")
        self.assertEqual(outcome.reason_code, "topup_expired")

    async def test_wallet_pay_cancels_pending_paynow_topup(self) -> None:
        await self._feed(_cb_update(f"catalog:p:{self.inv_id}:0:0"))
        reqs = await self._feed(_msg_update("1", message_id=150))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        wallet_cb = confirm.reply_markup.inline_keyboard[0][0].callback_data
        paynow_cb = confirm.reply_markup.inline_keyboard[1][0].callback_data

        # Customer taps Pay now first, then switches to Pay with wallet.
        await self._feed(_cb_update(paynow_cb, message_id=151))
        await self._feed(_cb_update(wallet_cb, message_id=152))

        now = datetime.now(UTC)
        async with self.sessions.begin() as session:
            topup = await session.scalar(select(WalletTopup))
            assert topup is not None
            self.assertEqual(topup.status, "cancelled")
            job = await session.scalar(select(StoreJob).where(StoreJob.kind == "topup_expire"))
            assert job is not None
            job.available_at = now - timedelta(seconds=5)

        sent_to_customer: list[str] = []

        class _FakeSender:
            async def send_message(
                self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
            ) -> None:
                del parse_mode
                if chat_id == CUSTOMER:
                    sent_to_customer.append(text)

        worker = StoreJobWorker(self.sessions, bot_id=1)
        register_store_job_handlers(
            worker, self.sessions, self.cipher, telegram_sender=_FakeSender()
        )
        await worker.run_once()
        self.assertFalse(any("bị hủy" in text for text in sent_to_customer))

    async def test_free_zero_price_product_shows_single_confirm_button_and_skips_ledger(
        self,
    ) -> None:
        from resellerbot_studio.db.models import WalletTransaction

        async with self.sessions.begin() as session:
            cat = await session.scalar(select(CatalogCategory).where(CatalogCategory.bot_id == 1))
            assert cat is not None
            free_prod = CatalogProduct(
                bot_id=1,
                category_id=cat.id,
                name_vi="Quà tặng miễn phí",
                name_en="Free Gift",
                price_vnd=0,
                fulfillment_mode="manual",
                stock_quantity=5,
                is_visible=True,
            )
            session.add(free_prod)
            await session.flush()
            free_id = free_prod.id

        await self._feed(_cb_update(f"catalog:p:{free_id}:0:0"))
        reqs = await self._feed(_msg_update("2", message_id=160))
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        self.assertIn("Đơn hàng miễn phí", confirm.text)
        rows = confirm.reply_markup.inline_keyboard
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0].text, "✅ Xác nhận")
        ok_cb = rows[0][0].callback_data

        reqs = await self._feed(_cb_update(ok_cb, message_id=161))
        done = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertEqual(done.parse_mode, "HTML")
        self.assertIn("<b>✅ Đặt hàng thành công</b>", done.text)
        self.assertIn("🆔 Mã đơn: <code>ORD-", done.text)
        self.assertIn("🛍 Sản phẩm: Quà tặng miễn phí × 2", done.text)
        self.assertIn("💰 Tổng thanh toán: 0 VND", done.text)
        self.assertIn("💳 Số dư còn lại: 200.000 VND", done.text)
        self.assertIn("💬 Cần hỗ trợ hoặc giải đáp thắc mắc?", done.text)

        async with self.sessions() as session:
            order = await session.scalar(select(Order).where(Order.product_id_snapshot == free_id))
            assert order is not None
            self.assertEqual(order.total_vnd, 0)
            self.assertEqual(order.quantity, 2)
            # Zero-price orders never create a wallet transaction row.
            tx_count = await session.scalar(
                select(func.count(WalletTransaction.id)).where(
                    WalletTransaction.ref_type == "order",
                    WalletTransaction.ref_id == str(order.id),
                )
            )
            self.assertEqual(tx_count, 0)
            self.assertEqual(await get_balance(session, self.scope, CUSTOMER), 200_000)

        # Free checkout sessions cannot generate a SePay QR payment.
        await self._feed(_cb_update(f"catalog:p:{free_id}:0:0"))
        reqs2 = await self._feed(_msg_update("1", message_id=162))
        confirm2 = next(r for r in reqs2 if isinstance(r, SendMessage))
        cs_id = int(confirm2.reply_markup.inline_keyboard[0][0].callback_data.split(":")[2])
        reqs3 = await self._feed(_cb_update(f"co:paynow:{cs_id}", callback_id="free-pn"))
        alert = next(r for r in reqs3 if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)
