import asyncio
import json
from datetime import UTC, datetime
from unittest import TestCase

from cryptography.fernet import Fernet
from db_helpers import prepare_sync_test_database
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.admin_api.app import create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    CatalogCategory,
    CatalogProduct,
    Order,
    StoreAuditEvent,
    SupplierPurchase,
    SupplierSource,
    UserPreference,
)
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.wallets import get_or_create_wallet, post_entry
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.scope import StoreScope

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
SESSION = "/api/admin/session"
LOGIN = {"email": "owner@example.test", "password": "test owner passphrase"}
TENANT_LOGIN = {"email": "tenant@example.test", "password": "tenant passphrase 123"}
CANARY_KEY = "CANARY_SECRET_KEY_987654"
CANARY_DELIVERY = "CANARY_DELIVERY_PAYLOAD_XYZ"
CANARY_ANSWER = "canary_customer@secret.test"
CANARY_WEBHOOK_SECRET = "CANARY_WEBHOOK_SECRET_112233"


class StoreAdminApiTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.password_hash = PasswordHash.recommended().hash(LOGIN["password"])
        cls.tenant_password_hash = PasswordHash.recommended().hash(TENANT_LOGIN["password"])

    def setUp(self) -> None:
        self.database_url = prepare_sync_test_database(self, "store_admin_api.db")
        self.settings = AdminSettings(
            42,
            LOGIN["email"],
            self.password_hash,
            (ORIGIN,),
            encryption_key=Fernet.generate_key().decode("ascii"),
        )
        self.cipher = SecretCipher(self.settings.encryption_key)
        self.app = create_app(
            self.settings,
            self.database_url,
            webhook_base_url="https://bot.example.test",
        )
        self.client = self.enterContext(TestClient(self.app, base_url=ORIGIN))
        self._seed_data()

    def _run(self, coro):
        return asyncio.run(coro)

    def _seed_data(self) -> None:
        async def run():
            async with database_engine(self.database_url) as engine:
                await upgrade_database(engine)
                sessions = async_sessionmaker(engine)
                platform = PlatformRepository(sessions)
                _, tenant = await platform.create_tenant_with_owner(
                    name="Tenant B",
                    slug="tenant-b",
                    max_bots=2,
                    owner_email=TENANT_LOGIN["email"],
                    owner_password_hash=self.tenant_password_hash,
                    owner_display_name="Tenant B Owner",
                )
                assert tenant is not None
                _, bot2_row = await platform.create_bot(
                    tenant.tenant.id,
                    name="Bot Two",
                    slug="bot-two",
                    bot_token_encrypted=None,
                    owner_telegram_id=None,
                    status="draft",
                    webhook_secret="wh-b2",
                )
                assert bot2_row is not None
                self.bot2_id = bot2_row.bot.id
                self.tenant2_id = tenant.tenant.id

                async with sessions.begin() as session:
                    cat1 = CatalogCategory(
                        bot_id=1, name_vi="Kho", name_en="Stock", is_visible=True
                    )
                    cat2 = CatalogCategory(
                        bot_id=self.bot2_id, name_vi="Kho 2", name_en="Stock 2", is_visible=True
                    )
                    session.add_all([cat1, cat2])
                    await session.flush()
                    self.cat1_id = cat1.id
                    self.cat2_id = cat2.id

                    src1 = SupplierSource(
                        bot_id=1,
                        name="Src 1",
                        provider_type="canboso_v2",
                        api_url="https://sup.example.test",
                        api_key_encrypted=self.cipher.encrypt(CANARY_KEY),
                    )
                    session.add(src1)
                    await session.flush()
                    self.src1_id = src1.id

                    p_inv = CatalogProduct(
                        bot_id=1,
                        category_id=cat1.id,
                        name_vi="SP Kho",
                        name_en="Inventory Prod",
                        price_vnd=50_000,
                        fulfillment_mode="inventory",
                        unit_cost_vnd=20_000,
                        is_visible=True,
                    )
                    p_man = CatalogProduct(
                        bot_id=1,
                        category_id=cat1.id,
                        name_vi="SP Thủ công",
                        name_en="Manual Prod",
                        price_vnd=100_000,
                        fulfillment_mode="manual",
                        unit_cost_vnd=40_000,
                        is_visible=True,
                    )
                    p_sup = CatalogProduct(
                        bot_id=1,
                        category_id=cat1.id,
                        source_id=src1.id,
                        external_product_id="ext-1",
                        name_vi="SP Nguồn",
                        name_en="Supplier Prod",
                        price_vnd=80_000,
                        fulfillment_mode="supplier",
                        source_price_vnd=50_000,
                        is_visible=True,
                    )
                    session.add_all([p_inv, p_man, p_sup])
                    await session.flush()
                    self.p_inv_id = p_inv.id
                    self.p_man_id = p_man.id
                    self.p_sup_id = p_sup.id

                    session.add(UserPreference(bot_id=1, telegram_user_id=7001, language="vi"))
                    session.add(UserPreference(bot_id=1, telegram_user_id=7002, language="en"))

                    scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="system", actor_id="seed")
                    scope2 = StoreScope(
                        bot_id=self.bot2_id,
                        tenant_id=self.tenant2_id,
                        actor_kind="system",
                        actor_id="seed",
                    )
                    await post_entry(
                        session,
                        scope1,
                        7001,
                        kind="deposit",
                        delta_vnd=200_000,
                        idempotency_key="seed-dep-1",
                        ref_type="topup",
                        ref_id="t1",
                        actor_kind="webhook",
                        actor_id="sepay",
                    )
                    await get_or_create_wallet(session, scope2, 8001)

                    now = datetime.now(UTC)
                    o_man = Order(
                        bot_id=1,
                        order_code="ORD-MAN-1",
                        confirmation_id="c-man-1",
                        telegram_user_id=7001,
                        product_id_snapshot=p_man.id,
                        product_name_vi="SP Thủ công",
                        product_name_en="Manual Prod",
                        fulfillment_mode="manual",
                        source_origin="own",
                        quantity=1,
                        unit_price_vnd=100_000,
                        total_vnd=100_000,
                        expected_cost_vnd=40_000,
                        exchange_rate=25_000,
                        base_currency="locale_default",
                        display_currency="VND",
                        display_amount="100.000 VND",
                        locale="vi",
                        answers_encrypted=self.cipher.encrypt(json.dumps({"email": CANARY_ANSWER})),
                        delivery_encrypted=self.cipher.encrypt(
                            json.dumps({"items": [CANARY_DELIVERY]})
                        ),
                        status="processing",
                        version=1,
                        paid_at=now,
                        created_at=now,
                    )
                    o_sup = Order(
                        bot_id=1,
                        order_code="ORD-SUP-1",
                        confirmation_id="c-sup-1",
                        telegram_user_id=7001,
                        product_id_snapshot=p_sup.id,
                        product_name_vi="SP Nguồn",
                        product_name_en="Supplier Prod",
                        fulfillment_mode="supplier",
                        source_origin="supplier",
                        source_provider="canboso_v2",
                        source_id=src1.id,
                        source_id_snapshot=src1.id,
                        quantity=1,
                        unit_price_vnd=80_000,
                        total_vnd=80_000,
                        exchange_rate=25_000,
                        base_currency="locale_default",
                        display_currency="VND",
                        display_amount="80.000 VND",
                        locale="vi",
                        status="processing",
                        needs_reconciliation=True,
                        version=1,
                        paid_at=now,
                        created_at=now,
                    )
                    o_bot2 = Order(
                        bot_id=self.bot2_id,
                        order_code="ORD-BOT2-1",
                        confirmation_id="c-b2-1",
                        telegram_user_id=8001,
                        product_id_snapshot=1,
                        product_name_vi="Other",
                        product_name_en="Other",
                        fulfillment_mode="manual",
                        source_origin="own",
                        quantity=1,
                        unit_price_vnd=50_000,
                        total_vnd=50_000,
                        exchange_rate=25_000,
                        base_currency="locale_default",
                        display_currency="VND",
                        display_amount="50.000 VND",
                        locale="vi",
                        status="processing",
                        version=1,
                        paid_at=now,
                        created_at=now,
                    )
                    session.add_all([o_man, o_sup, o_bot2])
                    await session.flush()
                    self.o_man_id = o_man.id
                    self.o_sup_id = o_sup.id
                    self.o_bot2_id = o_bot2.id

                    session.add(
                        SupplierPurchase(
                            bot_id=1,
                            order_id=o_sup.id,
                            source_id=src1.id,
                            provider_type="canboso_v2",
                            external_idempotency_key="ext-idem-sup-1",
                            request_fingerprint="f" * 64,
                            status="unknown",
                        )
                    )

        self._run(run())

    def _login(self, creds: dict = LOGIN) -> None:
        resp = self.client.post(SESSION, json=creds, headers=HEADERS)
        self.assertEqual(resp.status_code, 204)

    def test_auth_origin_and_cross_bot_isolation(self) -> None:
        # 401 unauthenticated
        resp = self.client.get("/api/admin/bots/1/overview")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.headers.get("cache-control"), "no-store")

        self._login()
        # 403 bad origin on admin write
        resp = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": 1000, "reason": "bonus", "idempotency_key": "k-bad-origin"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(resp.status_code, 403)

        # 404 when path bot_id != active bot (active is bot 1)
        self.assertEqual(
            self.client.get(f"/api/admin/bots/{self.bot2_id}/overview").status_code, 404
        )
        # 404 for another bot's order ID even for super_admin
        resp = self.client.get(f"/api/admin/bots/1/orders/{self.o_bot2_id}")
        self.assertEqual(resp.status_code, 404)

        # Tenant B cannot access Bot 1
        self._login(TENANT_LOGIN)
        self.assertEqual(
            self.client.get("/api/admin/bots/1/overview", headers={"X-Bot-Id": "1"}).status_code,
            404,
        )

    def test_sepay_webhook_bypasses_origin_check(self) -> None:
        resp = self.client.post(
            "/webhooks/bank/sepay/1",
            content=b"{}",
            headers={"Origin": "https://sepay.vn", "Content-Type": "application/json"},
        )
        # 401 invalid signature (NOT 403 origin_not_allowed)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.headers.get("cache-control"), "no-store")

    def test_overview_and_customers_and_wallet_adjustment(self) -> None:
        self._login()
        ov = self.client.get("/api/admin/bots/1/overview")
        self.assertEqual(ov.status_code, 200)
        self.assertEqual(ov.headers.get("cache-control"), "no-store")
        data = ov.json()
        self.assertEqual(data["currency"], "VND")
        self.assertIsInstance(data["gross_revenue_vnd"], str)
        self.assertIsInstance(data["net_revenue_vnd"], str)
        self.assertIsInstance(data["gross_profit_vnd"], str)
        self.assertIn("health", data)
        self.assertIn("daily", data)

        # Customers list includes 7002 (no wallet) and 7001 (with wallet)
        cust = self.client.get("/api/admin/bots/1/customers")
        self.assertEqual(cust.status_code, 200)
        items = {c["telegram_user_id"]: c for c in cust.json()["items"]}
        self.assertIn("7001", items)
        self.assertIn("7002", items)
        self.assertEqual(items["7001"]["balance_vnd"], "200000")
        self.assertFalse(items["7002"]["has_wallet"])
        self.assertEqual(items["7002"]["balance_vnd"], "0")

        # Valid adjustment + idempotent replay + conflict + negative balance guard
        adj = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": 50000, "reason": "promo credit", "idempotency_key": "adj-1"},
            headers=HEADERS,
        )
        self.assertEqual(adj.status_code, 200)
        self.assertEqual(adj.json()["balance_after_vnd"], "250000")
        self.assertFalse(adj.json()["replayed"])

        replay = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": 50000, "reason": "promo credit", "idempotency_key": "adj-1"},
            headers=HEADERS,
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])

        conflict = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": 99999, "reason": "promo credit", "idempotency_key": "adj-1"},
            headers=HEADERS,
        )
        self.assertEqual(conflict.status_code, 409)

        overdraw = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": -999999, "reason": "bad debit", "idempotency_key": "adj-2"},
            headers=HEADERS,
        )
        self.assertEqual(overdraw.status_code, 409)

        # Invalid zero delta
        bad_zero = self.client.post(
            "/api/admin/bots/1/customers/7001/adjustments",
            json={"delta_vnd": 0, "reason": "zero", "idempotency_key": "adj-zero"},
            headers=HEADERS,
        )
        self.assertEqual(bad_zero.status_code, 422)

    def test_orders_no_secret_leak_audit_and_actions(self) -> None:
        self._login()
        lst = self.client.get("/api/admin/bots/1/orders")
        self.assertEqual(lst.status_code, 200)
        self.assertNotIn(CANARY_DELIVERY, lst.text)
        self.assertNotIn(CANARY_ANSWER, lst.text)

        detail = self.client.get(f"/api/admin/bots/1/orders/{self.o_man_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn(CANARY_DELIVERY, detail.text)
        self.assertNotIn(CANARY_ANSWER, detail.text)
        body = detail.json()
        self.assertIn("deliver", body["allowed_actions"])
        self.assertIn("refund", body["allowed_actions"])
        self.assertIn("email", body["masked_customer_answers"])

        # Audit logged for viewing masked customer answers
        async def check_audit():
            async with database_engine(self.database_url) as engine:
                sessions = async_sessionmaker(engine)
                async with sessions() as session:
                    return list(
                        (
                            await session.scalars(
                                select(StoreAuditEvent).where(
                                    StoreAuditEvent.bot_id == 1,
                                    StoreAuditEvent.action == "order_detail_viewed",
                                    StoreAuditEvent.entity_id == str(self.o_man_id),
                                )
                            )
                        ).all()
                    )

        audits = self._run(check_audit())
        self.assertEqual(len(audits), 1)

        # Stale version returns 409
        stale = self.client.post(
            f"/api/admin/bots/1/orders/{self.o_man_id}/deliver",
            json={"content": CANARY_DELIVERY, "idempotency_key": "del-1", "expected_version": 99},
            headers=HEADERS,
        )
        self.assertEqual(stale.status_code, 409)

        # Manual delivery succeeds without echoing raw content
        delivered = self.client.post(
            f"/api/admin/bots/1/orders/{self.o_man_id}/deliver",
            json={"content": CANARY_DELIVERY, "idempotency_key": "del-1", "expected_version": 1},
            headers=HEADERS,
        )
        self.assertEqual(delivered.status_code, 200)
        self.assertEqual(delivered.json()["status"], "completed")
        self.assertNotIn(CANARY_DELIVERY, delivered.text)

        # Resend delivery works
        resent = self.client.post(
            f"/api/admin/bots/1/orders/{self.o_man_id}/resend",
            json={"idempotency_key": "rs-1"},
            headers=HEADERS,
        )
        self.assertEqual(resent.status_code, 200)
        self.assertTrue(resent.json()["enqueued"])

        # Reconcile supplier order (complete)
        rec = self.client.post(
            f"/api/admin/bots/1/orders/{self.o_sup_id}/reconcile",
            json={
                "resolution": "complete",
                "evidence_code": "SUP-EV-1",
                "content": CANARY_DELIVERY,
                "actual_cost_vnd": 50000,
                "idempotency_key": "rec-1",
                "expected_version": 1,
            },
            headers=HEADERS,
        )
        self.assertEqual(rec.status_code, 200)
        self.assertEqual(rec.json()["status"], "completed")
        self.assertNotIn(CANARY_DELIVERY, rec.text)

    def test_inventory_import_and_summary_never_echo_secrets(self) -> None:
        self._login()
        imp = self.client.post(
            "/api/admin/bots/1/inventory/import",
            json={
                "product_id": self.p_inv_id,
                "lines": [CANARY_KEY, "SECOND_SECRET_LINE", CANARY_KEY, "  "],
                "unit_cost_vnd": 15000,
                "batch_key": "batch-1",
            },
            headers=HEADERS,
        )
        self.assertEqual(imp.status_code, 200)
        self.assertNotIn(CANARY_KEY, imp.text)
        self.assertEqual(imp.json()["imported_count"], 2)
        self.assertEqual(imp.json()["duplicate_count"], 1)
        self.assertEqual(imp.json()["skipped_empty_count"], 1)

        summary = self.client.get("/api/admin/bots/1/inventory")
        self.assertEqual(summary.status_code, 200)
        self.assertNotIn(CANARY_KEY, summary.text)
        self.assertNotIn("SECOND_SECRET_LINE", summary.text)
        self.assertEqual(summary.json()["items"][0]["available_count"], 2)

        # Non-inventory product returns 409
        bad_mode = self.client.post(
            "/api/admin/bots/1/inventory/import",
            json={
                "product_id": self.p_man_id,
                "lines": ["abc"],
                "unit_cost_vnd": 1000,
                "batch_key": "b-bad",
            },
            headers=HEADERS,
        )
        self.assertEqual(bad_mode.status_code, 409)

        # Validation error must never echo secret lines
        bad_val = self.client.post(
            "/api/admin/bots/1/inventory/import",
            json={
                "product_id": self.p_inv_id,
                "lines": [CANARY_KEY],
                "unit_cost_vnd": -5,
                "batch_key": "b-val",
            },
            headers=HEADERS,
        )
        self.assertEqual(bad_val.status_code, 422)
        self.assertNotIn(CANARY_KEY, bad_val.text)

    def test_product_fulfillment_mode_and_lock_and_bank_settings_preserved(self) -> None:
        self._login()
        # Creating product with fulfillment_mode='manual' and unit_cost_vnd
        created = self.client.post(
            "/api/admin/products",
            json={
                "category_id": self.cat1_id,
                "name_vi": "Mới",
                "name_en": "New",
                "price_vnd": 50000,
                "fulfillment_mode": "manual",
                "unit_cost_vnd": 12000,
            },
            headers=HEADERS,
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["fulfillment_mode"], "manual")
        self.assertEqual(created.json()["unit_cost_vnd"], 12000)

        # Cannot create non-supplier product with fulfillment_mode='supplier'
        bad = self.client.post(
            "/api/admin/products",
            json={
                "category_id": self.cat1_id,
                "name_vi": "Bad",
                "name_en": "Bad",
                "price_vnd": 50000,
                "fulfillment_mode": "supplier",
            },
            headers=HEADERS,
        )
        self.assertEqual(bad.status_code, 422)

        # Changing fulfillment_mode while active order exists returns 409
        locked = self.client.put(
            f"/api/admin/products/{self.p_man_id}",
            json={
                "category_id": self.cat1_id,
                "name_vi": "SP Thủ công",
                "name_en": "Manual Prod",
                "price_vnd": 100000,
                "fulfillment_mode": "inventory",
            },
            headers=HEADERS,
        )
        self.assertEqual(locked.status_code, 409)
        self.assertEqual(locked.json()["detail"], "product_fulfillment_locked")

        # Bank settings survive PUT/reset bot config
        bank_put = self.client.put(
            "/api/admin/bots/1/bank-settings",
            json={
                "expected_version": 0,
                "environment": "test",
                "bank_code": "VCB",
                "account_number": "1234567890",
                "account_name": "TEST SHOP",
                "webhook_secret": CANARY_WEBHOOK_SECRET,
                "is_enabled": True,
            },
            headers=HEADERS,
        )
        self.assertEqual(bank_put.status_code, 200)
        self.assertNotIn(CANARY_WEBHOOK_SECRET, bank_put.text)
        self.assertTrue(bank_put.json()["has_webhook_secret"])

        reset = self.client.post("/api/admin/bots/1/config/reset", headers=HEADERS)
        self.assertEqual(reset.status_code, 200)

        bank_get = self.client.get("/api/admin/bots/1/bank-settings")
        self.assertEqual(bank_get.status_code, 200)
        self.assertEqual(bank_get.json()["account_number"], "1234567890")
        self.assertTrue(bank_get.json()["has_webhook_secret"])
        self.assertNotIn(CANARY_WEBHOOK_SECRET, bank_get.text)
