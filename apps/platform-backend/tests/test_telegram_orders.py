import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, Order
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.db.wallets import get_or_create_wallet
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope

TEST_KEY = generate_encryption_key()
OWNER = 9001
CUSTOMER = 4004
OTHER_USER = 5005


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
        "from": {"id": user_id, "is_bot": False, "first_name": "OrderUser"},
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
            "from": {"id": user_id, "is_bot": False, "first_name": "OrderUser"},
            "chat_instance": "chat-o",
            "data": data,
            "message": {
                "message_id": message_id,
                "date": 1760000000,
                "chat": {"id": user_id, "type": "private"},
                "text": "Orders",
            },
        },
    }


def _buttons(method: SendMessage | EditMessageText) -> dict[str, str]:
    markup = method.reply_markup
    if markup is None:
        return {}
    return {
        btn.text: btn.callback_data
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data
    }


class TelegramOrdersAndManualDeliveryTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        url = await prepare_test_database(self, "tg_orders.db")
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        self.cipher = SecretCipher(TEST_KEY)
        self.scope = StoreScope(bot_id=1, tenant_id=1, actor_kind="system")
        self.next_msg_id = 200
        self.next_update_id = 1

        async with self.sessions.begin() as session:
            bot = await session.get(BotInstance, 1)
            bot.status = "active"
            bot.enabled_modules = ["store"]
            bot.owner_telegram_id = OWNER

            await get_or_create_wallet(session, self.scope, CUSTOMER)
            await get_or_create_wallet(session, self.scope, OTHER_USER)

            # Completed order with decrypted delivery content (contains Markdown chars)
            self.completed_order = Order(
                bot_id=1,
                order_code="ORD-COMP000001",
                confirmation_id="conf-comp-1",
                telegram_user_id=CUSTOMER,
                product_id_snapshot=1,
                product_name_vi="Tài khoản Pro",
                product_name_en="Pro Account",
                fulfillment_mode="inventory",
                source_origin="own",
                quantity=1,
                unit_price_vnd=50_000,
                total_vnd=50_000,
                expected_cost_vnd=12_345,
                actual_cost_vnd=12_345,
                profit_vnd=37_655,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="50000",
                payment_channel="wallet_vnd",
                locale="vi",
                delivery_encrypted=self.cipher.encrypt(
                    json.dumps({"items": ["user_a:pass*123[secret]"], "receipt": None})
                ),
                delivery_status="sent",
                status="completed",
            )
            # Manual pending order awaiting owner delivery
            self.manual_order = Order(
                bot_id=1,
                order_code="ORD-MANU000002",
                confirmation_id="conf-manu-2",
                telegram_user_id=CUSTOMER,
                product_id_snapshot=2,
                product_name_vi="Nâng cấp thủ công",
                product_name_en="Manual Upgrade",
                fulfillment_mode="manual",
                source_origin="own",
                quantity=1,
                unit_price_vnd=80_000,
                total_vnd=80_000,
                expected_cost_vnd=30_000,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount="80000",
                payment_channel="wallet_vnd",
                locale="vi",
                answers_encrypted=self.cipher.encrypt(
                    json.dumps({"customer_email": "target@example.com"})
                ),
                delivery_status="pending",
                status="pending",
            )
            session.add_all([self.completed_order, self.manual_order])
            # Add extra orders for pagination (>8)
            for idx in range(3, 11):
                session.add(
                    Order(
                        bot_id=1,
                        order_code=f"ORD-PAGE0000{idx:02d}",
                        confirmation_id=f"conf-page-{idx}",
                        telegram_user_id=CUSTOMER,
                        product_id_snapshot=1,
                        product_name_vi=f"Món {idx}",
                        product_name_en=f"Item {idx}",
                        fulfillment_mode="inventory",
                        source_origin="own",
                        quantity=1,
                        unit_price_vnd=10_000,
                        total_vnd=10_000,
                        exchange_rate=25_000,
                        base_currency="locale_default",
                        display_currency="VND",
                        display_amount="10000",
                        payment_channel="wallet_vnd",
                        locale="vi",
                        status="pending",
                    )
                )

        self.users = UserRepository(self.sessions, bot_id=1)
        await self.users.set_language(CUSTOMER, "vi")
        await self.users.set_language(OTHER_USER, "vi")
        await self.users.set_language(OWNER, "vi")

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

    async def test_orders_list_pagination_and_detail_privacy(self) -> None:
        reqs = await self._feed(_msg_update("/orders"))
        list0 = next(r for r in reqs if isinstance(r, SendMessage))
        btns0 = _buttons(list0)
        next_cb = next(v for v in btns0.values() if v == "ord:l:1")

        # Page 1 includes completed_order
        reqs = await self._feed(_cb_update(next_cb))
        list1 = next(r for r in reqs if isinstance(r, EditMessageText))
        detail_cb = next(v for v in _buttons(list1).values() if "ORD-COMP000001" in v)

        # Owner of order sees delivery plaintext with parse_mode=None, zero cost/profit
        reqs = await self._feed(_cb_update(detail_cb))
        detail = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIsNone(detail.parse_mode)
        self.assertIn("user_a:pass*123[secret]", detail.text)
        self.assertNotIn("12.345", detail.text)
        self.assertNotIn("12,345", detail.text)
        self.assertNotIn("37.655", detail.text)
        self.assertNotIn("37,655", detail.text)

        # Another user cannot read the order
        reqs = await self._feed(_cb_update(detail_cb, user_id=OTHER_USER))
        alert = next(r for r in reqs if isinstance(r, AnswerCallbackQuery))
        self.assertTrue(alert.show_alert)

    async def test_admin_manual_delivery_owner_only(self) -> None:
        # Non-owner rejected from /admin and manual delivery callback
        self.assertEqual(await self._feed(_msg_update("/admin", user_id=CUSTOMER)), [])
        self.assertEqual(await self._feed(_cb_update("admin:m:0:0:", user_id=CUSTOMER)), [])

        # Owner opens /admin -> Manual Delivery
        reqs = await self._feed(_msg_update("/admin", user_id=OWNER))
        home = next(r for r in reqs if isinstance(r, SendMessage))
        manual_cb = next(v for v in _buttons(home).values() if v.startswith("admin:m:"))

        reqs = await self._feed(_cb_update(manual_cb, user_id=OWNER))
        queue = next(r for r in reqs if isinstance(r, EditMessageText))
        ord_cb = next(v for k, v in _buttons(queue).items() if "ORD-MANU000002" in k)

        reqs = await self._feed(_cb_update(ord_cb, user_id=OWNER))
        detail = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIn("ta***@example.com", detail.text)
        self.assertNotIn("target@example.com", detail.text)
        deliver_cb = next(v for v in _buttons(detail).values() if v.startswith("admin:f:"))

        # Tap Deliver -> ForceReply prompt
        reqs = await self._feed(_cb_update(deliver_cb, user_id=OWNER))
        prompt = next(r for r in reqs if isinstance(r, SendMessage))
        prompt_id = self.next_msg_id

        # Non-owner reply ignored
        self.assertEqual(
            await self._feed(
                _msg_update(
                    "SPOOFED",
                    user_id=CUSTOMER,
                    message_id=77,
                    reply_to_id=prompt_id,
                    reply_to_text=prompt.text,
                )
            ),
            [],
        )

        # Owner replies with content -> confirmation screen
        reqs = await self._feed(
            _msg_update(
                "Delivered license: LIC-999",
                user_id=OWNER,
                message_id=78,
                reply_to_id=prompt_id,
                reply_to_text=prompt.text,
            )
        )
        confirm = next(r for r in reqs if isinstance(r, SendMessage))
        confirm_cb = next(v for v in _buttons(confirm).values() if v.startswith("admin:k:"))

        # Confirm send completes the order
        reqs = await self._feed(_cb_update(confirm_cb, user_id=OWNER))
        done = next(r for r in reqs if isinstance(r, EditMessageText))
        self.assertIn("ORD-MANU000002", done.text)

        async with self.sessions() as session:
            order = await session.scalar(select(Order).where(Order.order_code == "ORD-MANU000002"))
            self.assertEqual(order.status, "completed")
            self.assertIn("LIC-999", self.cipher.decrypt(order.delivery_encrypted))
