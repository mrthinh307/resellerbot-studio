import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase

import httpx
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from db_helpers import prepare_test_database
from pwdlib import PasswordHash
from sqlalchemy import func, select, text

from resellerbot_studio import config as app_config
from resellerbot_studio.admin_api.app import create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import derive_inventory_hmac_key, import_items
from resellerbot_studio.db.migrations import LATEST_MIGRATION_REVISION, upgrade_database
from resellerbot_studio.db.models import (
    BankEvent,
    BotSetting,
    CatalogProduct,
    InventoryItem,
    Order,
    StoreAuditEvent,
    StoreJob,
    SupplierPurchase,
    SupplierSource,
)
from resellerbot_studio.db.store_jobs import JobOutcome, claim_jobs, enqueue, finish_job
from resellerbot_studio.db.store_reports import VN_TZ, operational_health, overview
from resellerbot_studio.db.wallets import get_balance, list_entries
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.checkout import CheckoutService
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.topups import create_topup
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers
from resellerbot_studio.suppliers.canboso import CanbosoV2Adapter

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
ADMIN_EMAIL = "e2e-super@example.test"
ADMIN_PASSWORD = "super-secret-admin-pass"

# Secret redaction canaries — MUST never appear in API responses, audit, alerts, or logs.
CANARY_SEPAY_SECRET = "CANARY_SEPAY_WHSEC_7f8a9b0c"
CANARY_SUPPLIER_KEY = "tgb_CANARY_SUPPLIER_KEY_1a2b3c4d"
CANARY_INVENTORY_KEY = "CANARY_INV_CRED_9x8y7z@example.test:s3cr3tPass"
CANARY_MANUAL_DELIVERY = "CANARY_MANUAL_RECEIPT_4m5n6p_TOKEN"
CANARY_SUPPLIER_DELIVERY = "CANARY_SUPPLIER_CRED_8q9r0s@example.test:supPass"


def _upgrade_to(sync_conn, revision: str) -> None:
    alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
    alembic.attributes["connection"] = sync_conn
    command.upgrade(alembic, revision)


def _sign_sepay(raw_body: bytes, secret: str, ts: int) -> dict[str, str]:
    ts_str = str(ts)
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{ts_str}.".encode("utf-8") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-SePay-Signature": f"sha256={digest}",
        "X-SePay-Timestamp": ts_str,
    }


def _sepay_payload(
    *,
    tx_id: str,
    amount_vnd: int,
    account_number: str,
    content: str,
    transferred_at: datetime,
    bank_code: str = "VCB",
) -> bytes:
    vn_dt = transferred_at.astimezone(VN_TZ)
    return json.dumps(
        {
            "id": tx_id,
            "gateway": bank_code,
            "transactionDate": vn_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "accountNumber": account_number,
            "subAccount": "",
            "code": "",
            "content": content,
            "transferType": "in",
            "transferAmount": amount_vnd,
        }
    ).encode("utf-8")


class _FakeTelegramSender:
    def __init__(self) -> None:
        self.messages: list[tuple[int, int, str]] = []

    async def send_message(
        self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
    ) -> None:
        del parse_mode
        self.messages.append((bot_id, chat_id, text))


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


class StoreEndToEndTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.password_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    async def test_full_store_lifecycle_isolation_recovery_and_redaction(self) -> None:
        log_handler = _LogCaptureHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(log_handler)
        self.addCleanup(root_logger.removeHandler, log_handler)

        db_url = await prepare_test_database(self, "store_e2e.db")
        encryption_key = Fernet.generate_key().decode("ascii")
        cipher = SecretCipher(encryption_key)
        hmac_key = derive_inventory_hmac_key(encryption_key)
        now = datetime.now(UTC)

        # a. Upgrade from 0011 -> 0014 with 2 tenants, 3 bots (2 in Tenant 1, 1 in Tenant 2),
        #    and legacy self-stocked product that must backfill to unconfigured.
        async with database_engine(db_url) as engine:
            async with engine.begin() as conn:
                await conn.run_sync(_upgrade_to, "0011_category_grid_settings")
                await conn.execute(
                    text(
                        "UPDATE bots SET status = 'active', owner_telegram_id = 777001, "
                        "enabled_modules = '[\"store\"]' WHERE id = 1"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO tenants (id, slug, name, status, max_bots) "
                        "VALUES (2, 'tenant-two', 'Tenant Two', 'active', 3)"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO bots (id, tenant_id, name, slug, status, owner_telegram_id, "
                        "enabled_modules) VALUES "
                        "(2, 1, 'Bot 1B', 'bot-1b', 'active', 777002, '[\"store\"]'), "
                        "(3, 2, 'Bot 2A', 'bot-2a', 'active', 777003, '[\"store\"]')"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO catalog_categories (id, bot_id, name_vi, name_en, is_visible) "
                        "VALUES "
                        "(10, 1, 'Nhóm 1', 'Cat 1', TRUE), "
                        "(20, 2, 'Nhóm 2', 'Cat 2', TRUE), "
                        "(30, 3, 'Nhóm 3', 'Cat 3', TRUE)"
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO catalog_products "
                        "(id, bot_id, category_id, name_vi, name_en, price_vnd, is_visible) "
                        "VALUES (100, 1, 10, 'SP Cũ', 'Legacy Self', 50000, TRUE)"
                    )
                )

            await upgrade_database(engine)

            async with engine.connect() as conn:
                self.assertEqual(
                    await conn.scalar(text("SELECT version_num FROM alembic_version")),
                    LATEST_MIGRATION_REVISION,
                )
                self.assertEqual(LATEST_MIGRATION_REVISION, "0017_allow_zero_price")
                legacy_mode = await conn.scalar(
                    text("SELECT fulfillment_mode FROM catalog_products WHERE id = 100")
                )
                self.assertEqual(legacy_mode, "unconfigured")

        # Prepare supplier mock transport (Canboso v2) + real app + worker.
        purchase_calls: list[dict] = []

        def supplier_handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/api/v2/telegram-buyer/purchase":
                body = json.loads(request.content.decode("utf-8"))
                purchase_calls.append(
                    {
                        "idempotency_key": request.headers.get("Idempotency-Key"),
                        "body": body,
                    }
                )
                return httpx.Response(
                    200,
                    json={
                        "success": True,
                        "order": {
                            "orderCode": "CBS-E2E-001",
                            "status": "completed",
                            "fulfillmentStatus": "delivered",
                        },
                        "payment": {
                            "amount": 35000,
                            "currency": "VND",
                        },
                        "delivery": {
                            "accounts": [CANARY_SUPPLIER_DELIVERY],
                        },
                    },
                )
            return httpx.Response(404, json={"error": "not_found"})

        mock_transport = httpx.MockTransport(supplier_handler)

        def adapter_factory(provider_type: str, api_url: str, api_key: str):
            return CanbosoV2Adapter(
                api_url,
                api_key,
                usd_to_vnd_rate=25_000,
                transport=mock_transport,
            )

        settings = AdminSettings(
            owner_id=777001,
            email=ADMIN_EMAIL,
            password_hash=self.password_hash,
            allowed_origins=(ORIGIN,),
            encryption_key=encryption_key,
        )
        app = create_app(
            settings,
            db_url,
            webhook_base_url="https://hooks.example.test",
            supplier_adapter_factory=adapter_factory,
        )

        sender = _FakeTelegramSender()
        api_responses_text: list[str] = []

        async with app.router.lifespan_context(app):
            sessions = app.state.sessions
            scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="system", actor_id="e2e")
            scope2 = StoreScope(bot_id=2, tenant_id=1, actor_kind="system", actor_id="e2e")
            scope3 = StoreScope(bot_id=3, tenant_id=2, actor_kind="system", actor_id="e2e")

            # Seed supplier source + products across all 3 fulfillment modes for Bot 1,
            # plus an active product in Bot 2 and Bot 3 to test isolation.
            async with sessions.begin() as session:
                bot1_setting = await session.get(BotSetting, 1)
                if bot1_setting is not None:
                    bot1_setting.owner_order_alerts = True
                    bot1_setting.shop_name = "E2E Flagship"

                source = SupplierSource(
                    bot_id=1,
                    name="E2E Canboso",
                    provider_type="canboso_v2",
                    api_url="https://canboso.example.test",
                    api_key_encrypted=cipher.encrypt(CANARY_SUPPLIER_KEY),
                    status="connected",
                )
                session.add(source)
                await session.flush()

                sup_product = CatalogProduct(
                    bot_id=1,
                    category_id=10,
                    source_id=source.id,
                    external_product_id="ext-gmail-1",
                    external_product_type="account",
                    name_vi="Gmail Nguồn",
                    name_en="Supplier Gmail",
                    price_vnd=60_000,
                    source_price_vnd=35_000,
                    stock_quantity=10,
                    fulfillment_mode="supplier",
                    is_visible=True,
                )
                inv_product = CatalogProduct(
                    bot_id=1,
                    category_id=10,
                    name_vi="Key Kho Riêng",
                    name_en="Inventory Key",
                    price_vnd=100_000,
                    unit_cost_vnd=40_000,
                    fulfillment_mode="inventory",
                    is_visible=True,
                )
                man_product = CatalogProduct(
                    bot_id=1,
                    category_id=10,
                    name_vi="Dịch Vụ Thủ Công",
                    name_en="Manual Service",
                    price_vnd=50_000,
                    unit_cost_vnd=10_000,
                    fulfillment_mode="manual",
                    is_visible=True,
                )
                bot2_product = CatalogProduct(
                    bot_id=2,
                    category_id=20,
                    name_vi="Bot 1B Item",
                    name_en="Bot 1B Item",
                    price_vnd=20_000,
                    fulfillment_mode="manual",
                    is_visible=True,
                )
                bot3_product = CatalogProduct(
                    bot_id=3,
                    category_id=30,
                    name_vi="Bot 2A Item",
                    name_en="Bot 2A Item",
                    price_vnd=25_000,
                    fulfillment_mode="manual",
                    is_visible=True,
                )
                session.add_all([sup_product, inv_product, man_product, bot2_product, bot3_product])
                await session.flush()
                sup_pid = sup_product.id
                inv_pid = inv_product.id
                man_pid = man_product.id
                bot2_pid = bot2_product.id
                bot3_pid = bot3_product.id

            worker = StoreJobWorker(sessions, lease_seconds=5, batch_size=20)
            register_store_job_handlers(
                worker,
                sessions,
                cipher,
                telegram_sender=sender,
                supplier_adapter_factory=adapter_factory,
            )

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
                # Login as super_admin
                resp = await client.post(
                    "/api/admin/session",
                    json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
                    headers=HEADERS,
                )
                self.assertEqual(resp.status_code, 204, resp.text)

                # b. Configure SePay bank settings via Admin API (secret is write-only)
                resp = await client.put(
                    "/api/admin/bots/1/bank-settings",
                    json={
                        "expected_version": 0,
                        "environment": "test",
                        "bank_code": "VCB",
                        "account_number": "001122334455",
                        "account_name": "E2E SHOP",
                        "webhook_secret": CANARY_SEPAY_SECRET,
                        "is_enabled": True,
                    },
                    headers=HEADERS,
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                api_responses_text.append(resp.text)
                bank_data = resp.json()
                self.assertTrue(bank_data["has_webhook_secret"])
                self.assertEqual(bank_data["account_number"], "001122334455")
                self.assertNotIn(CANARY_SEPAY_SECRET, resp.text)

                resp = await client.get("/api/admin/bots/1/bank-settings", headers=HEADERS)
                self.assertEqual(resp.status_code, 200)
                api_responses_text.append(resp.text)
                self.assertNotIn(CANARY_SEPAY_SECRET, resp.text)

                # Same Telegram user ID across all 3 bots
                shared_tg_uid = 999888777

                # Create topup NP... for Bot 1 customer
                topup1 = await create_topup(
                    sessions,
                    scope1,
                    shared_tg_uid,
                    expected_vnd=250_000,
                    request_key="e2e-topup-1",
                    now=now,
                )
                self.assertTrue(topup1.full_code.startswith("NP"))
                self.assertEqual(len(topup1.full_code), 18)

                # Send HMAC-signed SePay webhook -> credited once
                body1 = _sepay_payload(
                    tx_id="SEPAY-TX-1",
                    amount_vnd=250_000,
                    account_number="001122334455",
                    content=f"Chuyen khoan {topup1.full_code}",
                    transferred_at=now,
                )
                resp = await client.post(
                    "/webhooks/bank/sepay/1",
                    content=body1,
                    headers=_sign_sepay(body1, CANARY_SEPAY_SECRET, int(now.timestamp())),
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                api_responses_text.append(resp.text)

                # Duplicate replay -> still 1 credit
                resp = await client.post(
                    "/webhooks/bank/sepay/1",
                    content=body1,
                    headers=_sign_sepay(body1, CANARY_SEPAY_SECRET, int(now.timestamp())),
                )
                self.assertEqual(resp.status_code, 200)
                api_responses_text.append(resp.text)

                async with sessions() as session:
                    bal1 = await get_balance(session, scope1, shared_tg_uid)
                    self.assertEqual(bal1, 250_000)
                    txs, total_txs = await list_entries(session, scope1, shared_tg_uid)
                    self.assertEqual(total_txs, 1)
                    self.assertEqual(txs[0].kind, "deposit")

                # Mismatched amount -> needs_review -> admin resolves credit once
                topup2 = await create_topup(
                    sessions,
                    scope1,
                    shared_tg_uid,
                    expected_vnd=100_000,
                    request_key="e2e-topup-2",
                    now=now,
                )
                body2 = _sepay_payload(
                    tx_id="SEPAY-TX-2",
                    amount_vnd=120_000,
                    account_number="001122334455",
                    content=f"Nap nham {topup2.full_code}",
                    transferred_at=now,
                )
                resp = await client.post(
                    "/webhooks/bank/sepay/1",
                    content=body2,
                    headers=_sign_sepay(body2, CANARY_SEPAY_SECRET, int(now.timestamp())),
                )
                self.assertEqual(resp.status_code, 200)

                resp = await client.get(
                    "/api/admin/bots/1/bank-events?status=needs_review",
                    headers=HEADERS,
                )
                self.assertEqual(resp.status_code, 200)
                api_responses_text.append(resp.text)
                review_events = resp.json()["items"]
                self.assertEqual(len(review_events), 1)
                event_id = review_events[0]["id"]
                self.assertEqual(review_events[0]["amount_vnd"], "120000")
                self.assertEqual(review_events[0]["reason_code"], "amount_mismatch")

                # Resolve credit twice (same intent) -> still credited once (+120,000)
                for attempt in range(2):
                    resp = await client.post(
                        f"/api/admin/bots/1/bank-events/{event_id}/resolve",
                        json={
                            "decision": "credit",
                            "telegram_user_id": str(shared_tg_uid),
                            "reason": "verified bank statement",
                            "idempotency_key": f"e2e-resolve-{attempt}",
                        },
                        headers=HEADERS,
                    )
                    self.assertEqual(resp.status_code, 200, resp.text)
                    api_responses_text.append(resp.text)

                async with sessions() as session:
                    self.assertEqual(await get_balance(session, scope1, shared_tg_uid), 370_000)

                # d. Cross-bot isolation check: same Telegram ID has 0 balance in Bot 2 & Bot 3.
                async with sessions() as session:
                    self.assertEqual(await get_balance(session, scope2, shared_tg_uid), 0)
                    self.assertEqual(await get_balance(session, scope3, shared_tg_uid), 0)

                # Verify checkout cannot buy unconfigured legacy product or other bot's product
                checkout = CheckoutService(sessions, cipher)
                with self.assertRaises(Exception):
                    await checkout.start_checkout(
                        scope1,
                        shared_tg_uid,
                        chat_id=shared_tg_uid,
                        product_id=100,
                        language="vi",
                        usd_to_vnd_rate=25_000,
                    )
                with self.assertRaises(Exception):
                    await checkout.start_checkout(
                        scope1,
                        shared_tg_uid,
                        chat_id=shared_tg_uid,
                        product_id=bot2_pid,
                        language="vi",
                        usd_to_vnd_rate=25_000,
                    )
                with self.assertRaises(Exception):
                    await checkout.start_checkout(
                        scope1,
                        shared_tg_uid,
                        chat_id=shared_tg_uid,
                        product_id=bot3_pid,
                        language="vi",
                        usd_to_vnd_rate=25_000,
                    )

                # c1. Supplier mode purchase + lease-expiry crash/restart recovery check
                sup_draft = await checkout.start_checkout(
                    scope1,
                    shared_tg_uid,
                    chat_id=shared_tg_uid,
                    product_id=sup_pid,
                    language="vi",
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                sup_receipt = await checkout.confirm_wallet_purchase(
                    scope1,
                    shared_tg_uid,
                    confirmation_id=sup_draft.confirmation_id,
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                sup_order_id = sup_receipt.order_id

                # Simulate Worker 1 crashing after claiming supplier_purchase job
                t_crash = datetime.now(UTC) + timedelta(seconds=2)
                claims_1 = await claim_jobs(
                    sessions,
                    now=t_crash,
                    limit=1,
                    lease_seconds=5,
                    bot_id=1,
                    kinds=("supplier_purchase",),
                )
                self.assertEqual(len(claims_1), 1)
                stale_claim = claims_1[0]

                # After lease expires, Worker 2 reclaims and completes cleanly
                t_recover = t_crash + timedelta(seconds=10)
                processed = await worker.run_once(now=t_recover)
                self.assertGreaterEqual(processed, 1)

                # Old crashed Worker 1 tries to finalize -> rejected (False)
                old_finalized = await finish_job(
                    sessions,
                    bot_id=1,
                    job_id=stale_claim.id,
                    lease_version=stale_claim.lease_version,
                    outcome=JobOutcome(status="retry", error_code="late_crash"),
                    now=t_recover,
                )
                self.assertFalse(old_finalized)

                # Drain telegram_deliver & notification jobs
                t_drain = max(t_recover, datetime.now(UTC) + timedelta(seconds=2))
                for _ in range(5):
                    if await worker.run_once(now=t_drain) == 0:
                        break

                async with sessions() as session:
                    sup_order = await session.get(Order, sup_order_id)
                    assert sup_order is not None
                    self.assertEqual(sup_order.status, "completed")
                    self.assertEqual(sup_order.delivery_status, "sent")
                    self.assertEqual(sup_order.actual_cost_vnd, 35_000)
                    self.assertEqual(sup_order.profit_vnd, 25_000)
                    sp = await session.scalar(
                        select(SupplierPurchase).where(SupplierPurchase.order_id == sup_order_id)
                    )
                    assert sp is not None
                    self.assertEqual(sp.status, "fulfilled")
                self.assertEqual(len(purchase_calls), 1)

                # c2. Inventory mode: bulk import -> purchase -> deliver -> post-delivery refund
                #     MUST NOT return sold item to available stock!
                import_res = await import_items(
                    sessions,
                    cipher,
                    hmac_key,
                    StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1"),
                    product_id=inv_pid,
                    lines=[CANARY_INVENTORY_KEY],
                    unit_cost_vnd=40_000,
                    batch_key="e2e-batch-1",
                )
                self.assertEqual(import_res.imported_count, 1)

                inv_draft = await checkout.start_checkout(
                    scope1,
                    shared_tg_uid,
                    chat_id=shared_tg_uid,
                    product_id=inv_pid,
                    language="vi",
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                inv_receipt = await checkout.confirm_wallet_purchase(
                    scope1,
                    shared_tg_uid,
                    confirmation_id=inv_draft.confirmation_id,
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                inv_order_id = inv_receipt.order_id

                t_inv_drain = datetime.now(UTC) + timedelta(seconds=2)
                for _ in range(5):
                    if await worker.run_once(now=t_inv_drain) == 0:
                        break

                async with sessions() as session:
                    inv_order = await session.get(Order, inv_order_id)
                    assert inv_order is not None
                    self.assertEqual(inv_order.status, "completed")
                    self.assertEqual(inv_order.delivery_status, "sent")
                    self.assertEqual(inv_order.actual_cost_vnd, 40_000)
                    self.assertEqual(inv_order.profit_vnd, 60_000)
                    sold_item = await session.scalar(
                        select(InventoryItem).where(InventoryItem.order_id == inv_order_id)
                    )
                    assert sold_item is not None
                    self.assertEqual(sold_item.status, "sold")
                    inv_version = inv_order.version

                # Refund post-delivery via Admin API
                resp = await client.post(
                    f"/api/admin/bots/1/orders/{inv_order_id}/refund",
                    json={
                        "reason": "customer reported invalid key",
                        "idempotency_key": "e2e-refund-inv",
                        "expected_version": inv_version,
                        "recover_cost": False,
                    },
                    headers=HEADERS,
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                api_responses_text.append(resp.text)

                async with sessions() as session:
                    inv_item_after = await session.scalar(
                        select(InventoryItem).where(InventoryItem.product_id == inv_pid)
                    )
                    assert inv_item_after is not None
                    self.assertEqual(inv_item_after.status, "sold")
                    avail_count = await session.scalar(
                        select(func.count(InventoryItem.id)).where(
                            InventoryItem.product_id == inv_pid,
                            InventoryItem.status == "available",
                        )
                    )
                    self.assertEqual(avail_count, 0)

                # c3. Manual mode: debit -> pending -> Admin API deliver_manual -> worker delivers
                man_draft = await checkout.start_checkout(
                    scope1,
                    shared_tg_uid,
                    chat_id=shared_tg_uid,
                    product_id=man_pid,
                    language="en",
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                man_receipt = await checkout.confirm_wallet_purchase(
                    scope1,
                    shared_tg_uid,
                    confirmation_id=man_draft.confirmation_id,
                    usd_to_vnd_rate=25_000,
                    now=now,
                )
                man_order_id = man_receipt.order_id

                async with sessions() as session:
                    man_order = await session.get(Order, man_order_id)
                    assert man_order is not None
                    self.assertEqual(man_order.status, "pending")
                    man_version = man_order.version

                resp = await client.post(
                    f"/api/admin/bots/1/orders/{man_order_id}/deliver",
                    json={
                        "content": CANARY_MANUAL_DELIVERY,
                        "idempotency_key": "e2e-manual-deliver-1",
                        "expected_version": man_version,
                    },
                    headers=HEADERS,
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                api_responses_text.append(resp.text)

                t_man_drain = datetime.now(UTC) + timedelta(seconds=2)
                for _ in range(5):
                    if await worker.run_once(now=t_man_drain) == 0:
                        break

                async with sessions() as session:
                    man_order_done = await session.get(Order, man_order_id)
                    assert man_order_done is not None
                    self.assertEqual(man_order_done.status, "completed")
                    self.assertEqual(man_order_done.delivery_status, "sent")
                    self.assertEqual(man_order_done.actual_cost_vnd, 10_000)
                    self.assertEqual(man_order_done.profit_vnd, 40_000)

                # Confirm customer received all 3 deliveries via fake sender
                customer_msgs = [m[2] for m in sender.messages if m[1] == shared_tg_uid]
                self.assertTrue(any(CANARY_SUPPLIER_DELIVERY in m for m in customer_msgs))
                self.assertTrue(any(CANARY_INVENTORY_KEY in m for m in customer_msgs))
                self.assertTrue(any(CANARY_MANUAL_DELIVERY in m for m in customer_msgs))

                # Read list/detail endpoints to include them in canary redaction scan
                for path in (
                    "/api/admin/bots/1/orders",
                    f"/api/admin/bots/1/orders/{sup_order_id}",
                    f"/api/admin/bots/1/orders/{inv_order_id}",
                    f"/api/admin/bots/1/orders/{man_order_id}",
                    "/api/admin/bots/1/inventory",
                    "/api/admin/bots/1/customers",
                    f"/api/admin/bots/1/customers/{shared_tg_uid}/transactions",
                    "/api/admin/bots/1/overview",
                ):
                    r = await client.get(path, headers=HEADERS)
                    self.assertEqual(r.status_code, 200, f"{path}: {r.text}")
                    api_responses_text.append(r.text)

                # Cross-bot API isolation: Bot 2 cannot see Bot 1's order
                r_cross = await client.get(
                    f"/api/admin/bots/2/orders/{sup_order_id}",
                    headers={**HEADERS, "X-Bot-Id": "2"},
                )
                self.assertIn(r_cross.status_code, {403, 404})

                # Test enqueue helper stays isolated per bot
                async with sessions.begin() as session:
                    await enqueue(
                        session,
                        scope2,
                        kind="telegram_notify_owner",
                        ref_id="999999",
                        dedup_key="bot2:noop",
                    )
                async with sessions() as session:
                    bot1_jobs = await session.scalar(
                        select(func.count(StoreJob.id)).where(
                            StoreJob.bot_id == 1, StoreJob.dedup_key == "bot2:noop"
                        )
                    )
                    self.assertEqual(bot1_jobs, 0)

            # e. Secret redaction canary check across API responses, audit log, owner alerts & logs
            owner_alert_texts = [m[2] for m in sender.messages if m[1] in {777001, 777002, 777003}]
            self.assertGreater(len(owner_alert_texts), 0)

            async with sessions() as session:
                audit_rows = (await session.scalars(select(StoreAuditEvent))).all()
                audit_blob = " ".join(
                    f"{r.action} {r.entity_type} {r.entity_id} {r.reason_code}" for r in audit_rows
                )
                bank_events = (await session.scalars(select(BankEvent))).all()
                self.assertGreaterEqual(len(bank_events), 2)

            api_blob = "\n".join(api_responses_text)
            owner_blob = "\n".join(owner_alert_texts)
            log_blob = "\n".join(log_handler.records)

            for canary in (
                CANARY_SEPAY_SECRET,
                CANARY_SUPPLIER_KEY,
                CANARY_INVENTORY_KEY,
                CANARY_MANUAL_DELIVERY,
                CANARY_SUPPLIER_DELIVERY,
            ):
                self.assertNotIn(canary, api_blob, f"Canary leaked in API response: {canary}")
                self.assertNotIn(canary, audit_blob, f"Canary leaked in audit table: {canary}")
                self.assertNotIn(canary, owner_blob, f"Canary leaked in owner alert: {canary}")
                self.assertNotIn(canary, log_blob, f"Canary leaked in logs: {canary}")

            # f. Reconciliation & overview report matches ledger
            today_vn = now.astimezone(VN_TZ).date()
            async with sessions() as session:
                health = await operational_health(session, scope1, now=t_recover)
                self.assertEqual(health["ledger_discrepancy_count"], 0)
                self.assertEqual(health["pending_bank_reviews_count"], 0)
                self.assertEqual(health["needs_reconciliation_orders_count"], 0)
                self.assertEqual(health["expired_lease_jobs_count"], 0)
                self.assertFalse(health["missing_owner_alert_target"])

                rep = await overview(
                    session,
                    scope1,
                    start_date=today_vn,
                    end_date=today_vn,
                    source="all",
                )
                # Completed today: supplier 60k (cost 35k), inventory 100k (cost 40k, refunded),
                # manual 50k (cost 10k).
                # Gross rev = 210k, refunded rev = 100k -> net rev = 110k
                # Cost = 85k, recovered = 0 -> gross profit = 110k - 85k = 25k
                self.assertEqual(rep["gross_revenue_vnd"], 210_000)
                self.assertEqual(rep["refunded_revenue_vnd"], 100_000)
                self.assertEqual(rep["net_revenue_vnd"], 110_000)
                self.assertEqual(rep["actual_cost_vnd"], 85_000)
                self.assertEqual(rep["gross_profit_vnd"], 25_000)

                # Balance math: 370k deposited - (60k + 100k + 50k) + 100k refund = 260k
                self.assertEqual(await get_balance(session, scope1, shared_tg_uid), 260_000)

                # Bot 2 has zero orders and zero ledger discrepancy
                rep2 = await overview(
                    session,
                    scope2,
                    start_date=today_vn,
                    end_date=today_vn,
                    source="all",
                )
                self.assertEqual(rep2["gross_revenue_vnd"], 0)
                self.assertEqual(rep2["net_revenue_vnd"], 0)
                self.assertEqual(rep2["gross_profit_vnd"], 0)
                health2 = await operational_health(session, scope2, now=t_recover)
                self.assertEqual(health2["ledger_discrepancy_count"], 0)
