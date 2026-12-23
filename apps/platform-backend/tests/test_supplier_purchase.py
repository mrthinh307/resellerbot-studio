import json
import logging
from decimal import Decimal
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase

import httpx
from db_helpers import prepare_test_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.bot_config import BotConfigRepository
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import (
    BotInstance,
    BotWallet,
    Order,
    StoreAuditEvent,
    StoreJob,
    SupplierPurchase,
    SupplierSource,
    WalletTransaction,
)
from resellerbot_studio.security import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.supplier_orders import SupplierOrderCoordinator
from resellerbot_studio.suppliers import (
    OrderLookupResult,
    PurchaseRequest,
    PurchaseResult,
    SupplierUnsupportedError,
    decimal_to_vnd_amount,
    provider_supports_purchase,
    sanitize_url_for_logs,
)
from resellerbot_studio.suppliers.canboso import CanbosoV2Adapter
from resellerbot_studio.suppliers.internal_source import InternalSourceV1Adapter

SECRET_API_KEY = "tgb_super_secret_buyer_key_123456"


class _FakeAdapter:
    supports_purchase: bool = True

    def __init__(
        self,
        *,
        purchase_result: PurchaseResult | Exception | None = None,
        lookup_result: OrderLookupResult | Exception | None = None,
    ) -> None:
        self.purchase_result = purchase_result
        self.lookup_result = lookup_result
        self.purchase_requests: list[PurchaseRequest] = []
        self.lookup_codes: list[str] = []

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        self.purchase_requests.append(request)
        if isinstance(self.purchase_result, Exception):
            raise self.purchase_result
        assert self.purchase_result is not None
        return self.purchase_result

    async def lookup_order(self, order_code: str) -> OrderLookupResult:
        self.lookup_codes.append(order_code)
        if isinstance(self.lookup_result, Exception):
            raise self.lookup_result
        assert self.lookup_result is not None
        return self.lookup_result


class DecimalAndLogSanitizationTests(TestCase):
    def test_decimal_to_vnd_amount_round_half_up(self) -> None:
        self.assertEqual(
            decimal_to_vnd_amount("1.235", "USD", usd_to_vnd_rate=25_000),
            30_875,
        )
        self.assertEqual(
            decimal_to_vnd_amount(Decimal("0.00002"), "USD", usd_to_vnd_rate=25_000),
            1,
        )
        self.assertEqual(
            decimal_to_vnd_amount("49999.5", "VND", usd_to_vnd_rate=25_000),
            50_000,
        )
        self.assertEqual(
            decimal_to_vnd_amount(100_000, "VND", usd_to_vnd_rate=25_000),
            100_000,
        )
        with self.assertRaises(ValueError):
            decimal_to_vnd_amount(1.5, "USD", usd_to_vnd_rate=25_000)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            decimal_to_vnd_amount("10", "EUR", usd_to_vnd_rate=25_000)

    def test_provider_supports_purchase_helper(self) -> None:
        self.assertTrue(provider_supports_purchase("canboso_v2"))
        self.assertFalse(provider_supports_purchase("internal_source_v1"))
        self.assertFalse(provider_supports_purchase("unknown_provider"))

    def test_sanitize_url_for_logs_redacts_secret_query(self) -> None:
        raw = f"https://supplier.example.test/api/v2/telegram-buyer/balance?key={SECRET_API_KEY}&foo=bar"
        cleaned = sanitize_url_for_logs(raw)
        self.assertNotIn(SECRET_API_KEY, cleaned)
        self.assertNotIn("key=", cleaned)
        self.assertIn("foo=bar", cleaned)

        only_key = (
            f"https://supplier.example.test/api/v2/telegram-buyer/products?key={SECRET_API_KEY}"
        )
        cleaned_only = sanitize_url_for_logs(only_key)
        self.assertEqual(
            cleaned_only,
            "https://supplier.example.test/api/v2/telegram-buyer/products",
        )


class CanbosoPurchaseAdapterTests(IsolatedAsyncioTestCase):
    async def test_purchase_fulfilled_vnd_and_usd_decimal(self) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/api/v2/telegram-buyer/purchase")
            self.assertNotIn("key", request.url.params)
            self.assertEqual(request.headers.get("Idempotency-Key"), "idem-order-1001")
            body = json.loads(request.content)
            self.assertEqual(body["key"], SECRET_API_KEY)
            self.assertEqual(body["product_id"], "prod-gpt")
            self.assertEqual(body["quantity"], 2)
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "order": {
                        "orderCode": "CB-1001",
                        "status": "completed",
                        "fulfillmentStatus": "fulfilled",
                        "quantity": 2,
                        "bonusQuantity": 1,
                    },
                    "payment": {"amount": 4.19, "currency": "USD"},
                    "delivery": {"accounts": ["u1:p1", "u2:p2"]},
                },
            )

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            usd_to_vnd_rate=25_001,
            transport=httpx.MockTransport(handler),
        )
        result = await adapter.purchase(
            PurchaseRequest(
                idempotency_key="idem-order-1001",
                external_product_id="prod-gpt",
                quantity=2,
            )
        )
        self.assertEqual(result.status, "fulfilled")
        self.assertEqual(result.external_order_code, "CB-1001")
        self.assertEqual(result.actual_cost_currency, "USD")
        self.assertEqual(result.actual_cost_amount, "4.19")
        # Decimal("4.19") * 25001 = 104754.19 -> 104754
        self.assertEqual(result.actual_cost_vnd, 104_754)
        self.assertEqual(result.delivered_items, ("u1:p1", "u2:p2"))
        self.assertEqual(result.delivered_quantity, 2)
        self.assertEqual(result.bonus_quantity, 1)

        # VND path
        def handler_vnd(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                201,
                json={
                    "order": {
                        "orderCode": "CB-1002",
                        "status": "completed",
                        "fulfillmentStatus": "fulfilled",
                        "quantity": 1,
                    },
                    "payment": {"amount": 75000, "currency": "VND"},
                    "delivery": {"accounts": ["acc:pass"]},
                },
            )

        adapter_vnd = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            transport=httpx.MockTransport(handler_vnd),
        )
        res_vnd = await adapter_vnd.purchase(
            PurchaseRequest(
                idempotency_key="idem-order-1002",
                external_product_id="prod-canva",
                quantity=1,
            )
        )
        self.assertEqual(res_vnd.status, "fulfilled")
        self.assertEqual(res_vnd.actual_cost_vnd, 75_000)
        self.assertEqual(res_vnd.actual_cost_currency, "VND")

    async def test_purchase_accepted_waiting_seller(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "order": {
                        "orderCode": "CB-WAIT-1",
                        "status": "paid",
                        "fulfillmentStatus": "waiting_seller",
                        "quantity": 1,
                    },
                    "payment": {"amount": 120000, "currency": "VND"},
                    "delivery": {"accounts": []},
                },
            )

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            transport=httpx.MockTransport(handler),
        )
        result = await adapter.purchase(
            PurchaseRequest(
                idempotency_key="idem-wait-0001",
                external_product_id="prod-slot",
                quantity=1,
                product_type="slot",
                answers={"customer_email": "buyer@example.com"},
            )
        )
        self.assertEqual(result.status, "accepted")
        self.assertEqual(result.external_order_code, "CB-WAIT-1")
        self.assertEqual(result.delivered_items, ())
        self.assertEqual(result.actual_cost_vnd, 120_000)

    async def test_purchase_payload_mapping_and_strict_validation(self) -> None:
        bodies: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "order": {"orderCode": "CB-MAP", "fulfillmentStatus": "waiting_seller"},
                    "payment": {"amount": 50000, "currency": "VND"},
                },
            )

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            transport=httpx.MockTransport(handler),
        )
        await adapter.purchase(
            PurchaseRequest(
                idempotency_key="idem-slot-001",
                external_product_id="p-slot",
                quantity=1,
                product_type="slot",
                answers={"customer_email": "Buyer@Example.com"},
            )
        )
        await adapter.purchase(
            PurchaseRequest(
                idempotency_key="idem-biz-0001",
                external_product_id="p-biz",
                quantity=1,
                product_type="slot_chatgpt_business",
                answers={"customer_email": "biz@example.com", "slot_months": 3},
            )
        )
        await adapter.purchase(
            PurchaseRequest(
                idempotency_key="idem-upg-0001",
                external_product_id="p-upg",
                quantity=2,
                product_type="upgrade_account",
                answers={"customer_accounts": ["one@example.com", "two@example.com"]},
            )
        )
        self.assertEqual(bodies[0]["customer_email"], "buyer@example.com")
        self.assertEqual(bodies[1]["customer_email"], "biz@example.com")
        self.assertEqual(bodies[1]["slot_months"], 3)
        self.assertEqual(bodies[2]["customer_accounts"], ["one@example.com", "two@example.com"])

        # Short idempotency key rejected before HTTP call
        with self.assertRaises(Exception) as short_ctx:
            await adapter.purchase(
                PurchaseRequest(
                    idempotency_key="short",
                    external_product_id="p-slot",
                    quantity=1,
                )
            )
        self.assertEqual(getattr(short_ctx.exception, "code", None), "invalid_idempotency_key")

        # Duplicate accounts rejected for upgrade_account
        with self.assertRaises(Exception):
            await adapter.purchase(
                PurchaseRequest(
                    idempotency_key="idem-dup-0001",
                    external_product_id="p-upg",
                    quantity=2,
                    product_type="upgrade_account",
                    answers={"customer_accounts": ["dup@example.com", "DUP@example.com"]},
                )
            )

        # Arbitrary unknown field rejected
        with self.assertRaises(Exception):
            await adapter.purchase(
                PurchaseRequest(
                    idempotency_key="idem-unk-0001",
                    external_product_id="p-gen",
                    quantity=1,
                    product_type="account",
                    answers={"unexpected_field": "evil"},
                )
            )

    async def test_purchase_error_classification_matrix(self) -> None:
        cases: list[tuple[httpx.Response | Exception, str, str]] = [
            (
                httpx.Response(400, json={"error": "bad payload"}),
                "rejected",
                "supplier_bad_request",
            ),
            (
                httpx.Response(422, json={"error": "out of stock"}),
                "rejected",
                "supplier_out_of_stock",
            ),
            (
                httpx.Response(401, json={"error": "unauthorized"}),
                "rejected",
                "supplier_auth_failed",
            ),
            (httpx.Response(403, json={"error": "forbidden"}), "rejected", "supplier_auth_failed"),
            (
                httpx.Response(404, json={"error": "not found"}),
                "rejected",
                "supplier_product_not_found",
            ),
            (
                httpx.Response(
                    409, json={"code": "OUT_OF_STOCK", "message": "Product out of stock"}
                ),
                "rejected",
                "supplier_out_of_stock",
            ),
            (
                httpx.Response(409, json={"error": "Insufficient balance"}),
                "rejected",
                "supplier_insufficient_balance",
            ),
            (
                httpx.Response(
                    409, json={"error": "Idempotency key already used with different body"}
                ),
                "unknown",
                "supplier_idempotency_conflict",
            ),
            (
                httpx.Response(429, headers={"Retry-After": "17"}, json={}),
                "unknown",
                "supplier_rate_limited",
            ),
            (httpx.Response(503, text="Service Unavailable"), "unknown", "supplier_http_503"),
            (httpx.Response(200, text="not-json"), "unknown", "supplier_invalid_response"),
            (httpx.Response(200, json={"order": {}}), "unknown", "supplier_invalid_response"),
            (
                httpx.Response(302, headers={"Location": "https://evil.test"}),
                "unknown",
                "supplier_redirect",
            ),
            (httpx.ReadTimeout("timed out"), "unknown", "supplier_network_error"),
        ]
        for response_or_exc, expected_status, expected_code in cases:
            with self.subTest(expected_status=expected_status, expected_code=expected_code):

                def handler(_request: httpx.Request, item=response_or_exc) -> httpx.Response:
                    if isinstance(item, Exception):
                        raise item
                    return item

                adapter = CanbosoV2Adapter(
                    "https://supplier.example.test",
                    SECRET_API_KEY,
                    transport=httpx.MockTransport(handler),
                )
                result = await adapter.purchase(
                    PurchaseRequest(
                        idempotency_key="idem-err-0001",
                        external_product_id="prod-1",
                        quantity=1,
                    )
                )
                self.assertEqual(result.status, expected_status)
                self.assertEqual(result.error_code, expected_code)
                self.assertNotIn(SECRET_API_KEY, result.message)
                if expected_code == "supplier_rate_limited":
                    self.assertEqual(result.retry_after, 17)

    async def test_lookup_order_exact_match_and_header_auth(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/api/v2/telegram-buyer/orders")
            self.assertNotIn("key", request.url.params)
            self.assertEqual(request.headers.get("x-buyer-key"), SECRET_API_KEY)
            return httpx.Response(
                200,
                json={
                    "orders": [
                        {
                            "orderCode": "CB-OTHER",
                            "status": "completed",
                            "fulfillmentStatus": "fulfilled",
                            "payment": {"amount": 99999, "currency": "VND"},
                        },
                        {
                            "orderCode": "CB-TARGET",
                            "status": "paid",
                            "fulfillmentStatus": "waiting_seller",
                            "payment": {"amount": 2.5, "currency": "USD"},
                        },
                    ]
                },
            )

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            usd_to_vnd_rate=25_000,
            transport=httpx.MockTransport(handler),
        )
        found = await adapter.lookup_order("CB-TARGET")
        self.assertTrue(found.found)
        self.assertEqual(found.external_order_code, "CB-TARGET")
        self.assertEqual(found.order_status, "paid")
        self.assertEqual(found.fulfillment_status, "waiting_seller")
        self.assertEqual(found.actual_cost_amount, "2.5")
        self.assertEqual(found.actual_cost_currency, "USD")
        self.assertEqual(found.actual_cost_vnd, 62_500)

        missing = await adapter.lookup_order("CB-MISSING")
        self.assertFalse(missing.found)
        self.assertIsNone(missing.order_status)

    async def test_httpx_logs_do_not_leak_secret_key(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"balance": 1000, "currency": "VND"})

        adapter = CanbosoV2Adapter(
            "https://supplier.example.test",
            SECRET_API_KEY,
            transport=httpx.MockTransport(handler),
        )
        httpx_logger = logging.getLogger("httpx")
        self.assertGreaterEqual(httpx_logger.level, logging.WARNING)
        with self.assertLogs("httpx", level="INFO") as captured:
            await adapter.fetch_balance()
        joined = "\n".join(captured.output)
        self.assertNotIn(SECRET_API_KEY, joined)
        self.assertNotIn("key=", joined)


class InternalSourcePurchaseGuardTests(IsolatedAsyncioTestCase):
    async def test_internal_source_blocks_purchase_and_lookup(self) -> None:
        adapter = InternalSourceV1Adapter("https://internal.example.test", "secret-key-123")
        self.assertFalse(adapter.supports_purchase)
        with self.assertRaises(SupplierUnsupportedError) as p_ctx:
            await adapter.purchase(
                PurchaseRequest(
                    idempotency_key="idem-int-0001",
                    external_product_id="p-1",
                    quantity=1,
                )
            )
        self.assertEqual(p_ctx.exception.code, "supplier_purchase_unsupported")

        with self.assertRaises(SupplierUnsupportedError) as l_ctx:
            await adapter.lookup_order("ORD-1")
        self.assertEqual(l_ctx.exception.code, "supplier_purchase_unsupported")


class SupplierOrderCoordinatorTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database_url = await prepare_test_database(self, "supplier_orders.db")
        self.cipher = SecretCipher(generate_encryption_key())
        self.engine_ctx = database_engine(self.database_url)
        self.engine = await self.engine_ctx.__aenter__()
        self.addAsyncCleanup(self.engine_ctx.__aexit__, None, None, None)
        await upgrade_database(self.engine)
        self.sessions = async_sessionmaker(self.engine)
        self.config_repo = BotConfigRepository(self.sessions)
        self.catalog_repo = CatalogRepository(self.sessions, bot_id=1)

        async with self.sessions() as session:
            bot = await session.get(BotInstance, 1)
            assert bot is not None
            self.scope = StoreScope(
                bot_id=1,
                tenant_id=bot.tenant_id,
                actor_kind="worker",
                actor_id="test-worker",
            )

        self.source = await self.config_repo.create_supplier_source(
            1,
            name="Canboso Main",
            provider_type="canboso_v2",
            api_url="https://supplier.example.test",
            api_key_encrypted=self.cipher.encrypt(SECRET_API_KEY),
        )
        assert self.source is not None

        async with self.sessions.begin() as session:
            session.add(
                BotWallet(
                    bot_id=1,
                    telegram_user_id=5001,
                    balance_vnd=500_000,
                    deposit_code="DEP5001",
                    last_entry_seq=0,
                )
            )

    async def _seed_order(
        self,
        *,
        order_code: str,
        confirmation_id: str,
        idem_key: str,
        source_id: int | None = None,
        provider_type: str = "canboso_v2",
        external_order_code: str | None = None,
        sp_status: str = "pending",
        order_status: str = "pending",
        quantity: int = 1,
        total_vnd: int = 100_000,
        requirements_snapshot: dict[str, Any] | None = None,
        answers: dict[str, Any] | None = None,
    ) -> int:
        sid = self.source.id if source_id is None else source_id
        async with self.sessions.begin() as session:
            order = Order(
                bot_id=1,
                order_code=order_code,
                confirmation_id=confirmation_id,
                telegram_user_id=5001,
                product_id_snapshot=1,
                product_name_vi="SP Test",
                product_name_en="Test Product",
                fulfillment_mode="supplier",
                source_origin="supplier",
                source_provider=provider_type,
                source_id_snapshot=sid,
                source_id=sid,
                external_product_id="ext-prod-1",
                quantity=quantity,
                unit_price_vnd=total_vnd // quantity,
                total_vnd=total_vnd,
                expected_cost_vnd=80_000,
                exchange_rate=25_000,
                base_currency="locale_default",
                display_currency="VND",
                display_amount=str(total_vnd),
                locale="vi",
                requirements_snapshot=requirements_snapshot,
                answers_encrypted=(
                    self.cipher.encrypt(json.dumps(answers)) if answers is not None else None
                ),
                status=order_status,
            )
            session.add(order)
            await session.flush()
            sp = SupplierPurchase(
                bot_id=1,
                order_id=order.id,
                source_id=sid,
                provider_type=provider_type,
                external_idempotency_key=idem_key,
                request_fingerprint="fp-" + order_code,
                external_order_code=external_order_code,
                status=sp_status,
            )
            session.add(sp)
            await session.flush()
            return order.id

    async def test_execute_fulfilled_completes_order_and_enqueues_delivery(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-FUL-1",
            confirmation_id="conf-ful-1",
            idem_key="idem-ful-0001",
            total_vnd=120_000,
        )
        adapter = _FakeAdapter(
            purchase_result=PurchaseResult(
                status="fulfilled",
                external_order_code="CB-FUL-1",
                fulfillment_status="fulfilled",
                actual_cost_amount="80000",
                actual_cost_currency="VND",
                actual_cost_vnd=80_000,
                delivered_items=("user@test:secret",),
                delivered_quantity=1,
            )
        )
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.execute_supplier_purchase(self.scope, order_id)
        self.assertEqual(outcome.status, "completed")

        async with self.sessions() as session:
            order = await session.get(Order, order_id)
            sp = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == order_id)
            )
            jobs = list(
                (
                    await session.scalars(select(StoreJob).where(StoreJob.ref_id == str(order_id)))
                ).all()
            )
            assert order is not None and sp is not None
            self.assertEqual(order.status, "completed")
            self.assertTrue(order.was_completed)
            self.assertEqual(order.actual_cost_vnd, 80_000)
            self.assertEqual(order.profit_vnd, 40_000)
            self.assertEqual(
                json.loads(self.cipher.decrypt(order.delivery_encrypted or "")),
                ["user@test:secret"],
            )
            self.assertEqual(sp.status, "fulfilled")
            self.assertEqual(sp.external_order_code, "CB-FUL-1")
            self.assertEqual({j.kind for j in jobs}, {"telegram_deliver", "telegram_notify_owner"})

    async def test_execute_accepted_stays_processing_and_schedules_reconcile(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-ACC-1",
            confirmation_id="conf-acc-1",
            idem_key="idem-acc-0001",
            requirements_snapshot={"schema": "slot"},
            answers={"customer_email": "buyer@example.com"},
        )
        adapter = _FakeAdapter(
            purchase_result=PurchaseResult(
                status="accepted",
                external_order_code="CB-ACC-1",
                fulfillment_status="waiting_seller",
                actual_cost_amount="75000",
                actual_cost_currency="VND",
                actual_cost_vnd=75_000,
            )
        )
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.execute_supplier_purchase(self.scope, order_id)
        self.assertEqual(outcome.status, "completed")
        self.assertEqual(adapter.purchase_requests[0].product_type, "slot")
        self.assertEqual(
            adapter.purchase_requests[0].answers,
            {"customer_email": "buyer@example.com"},
        )

        async with self.sessions() as session:
            order = await session.get(Order, order_id)
            sp = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == order_id)
            )
            jobs = list(
                (
                    await session.scalars(select(StoreJob).where(StoreJob.ref_id == str(order_id)))
                ).all()
            )
            assert order is not None and sp is not None
            self.assertEqual(order.status, "processing")
            self.assertFalse(order.was_completed)
            self.assertEqual(sp.status, "accepted")
            self.assertIsNotNone(sp.next_reconcile_at)
            self.assertEqual([j.kind for j in jobs], ["supplier_reconcile"])

    async def test_execute_rejected_invokes_hook_or_marks_failed(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-REJ-1",
            confirmation_id="conf-rej-1",
            idem_key="idem-rej-0001",
        )
        adapter = _FakeAdapter(
            purchase_result=PurchaseResult(
                status="rejected",
                error_code="supplier_out_of_stock",
            )
        )
        hook_calls: list[tuple[int, str]] = []

        async def on_rejected(_session, _scope, oid: int, err: str, _now) -> None:
            hook_calls.append((oid, err))

        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.execute_supplier_purchase(
            self.scope, order_id, on_rejected=on_rejected
        )
        self.assertEqual(outcome.status, "completed")
        self.assertEqual(hook_calls, [(order_id, "supplier_out_of_stock")])

        # Without hook -> marks failed and notifies owner
        order_id_2 = await self._seed_order(
            order_code="ORD-REJ-2",
            confirmation_id="conf-rej-2",
            idem_key="idem-rej-0002",
        )
        await coordinator.execute_supplier_purchase(self.scope, order_id_2)
        async with self.sessions() as session:
            order2 = await session.get(Order, order_id_2)
            assert order2 is not None
            self.assertEqual(order2.status, "failed")
            self.assertEqual(order2.error_code, "supplier_out_of_stock")
            self.assertEqual(order2.delivery_status, "cancelled")

    async def test_execute_unknown_sets_needs_reconciliation_and_reuses_same_idempotency_key(
        self,
    ) -> None:
        order_id = await self._seed_order(
            order_code="ORD-UNK-1",
            confirmation_id="conf-unk-1",
            idem_key="idem-stable-key-999",
        )
        # First attempt: 429 rate limited -> retry with same key
        adapter = _FakeAdapter(
            purchase_result=PurchaseResult(
                status="unknown",
                error_code="supplier_rate_limited",
                retry_after=15,
            )
        )
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        out1 = await coordinator.execute_supplier_purchase(self.scope, order_id)
        self.assertEqual(out1.status, "retry")
        self.assertEqual(out1.retry_after_seconds, 15.0)

        # Second attempt: 503 unknown -> needs_attention, still processing, NO refund
        adapter.purchase_result = PurchaseResult(
            status="unknown",
            error_code="supplier_http_503",
        )
        out2 = await coordinator.execute_supplier_purchase(self.scope, order_id)
        self.assertEqual(out2.status, "needs_attention")
        self.assertEqual(len(adapter.purchase_requests), 2)
        self.assertEqual(adapter.purchase_requests[0].idempotency_key, "idem-stable-key-999")
        self.assertEqual(adapter.purchase_requests[1].idempotency_key, "idem-stable-key-999")

        async with self.sessions() as session:
            order = await session.get(Order, order_id)
            wallet = await session.get(BotWallet, (1, 5001))
            refund_txs = list(
                (
                    await session.scalars(
                        select(WalletTransaction).where(
                            WalletTransaction.bot_id == 1,
                            WalletTransaction.kind == "refund",
                        )
                    )
                ).all()
            )
            audits = list(
                (
                    await session.scalars(
                        select(StoreAuditEvent).where(StoreAuditEvent.entity_id == str(order_id))
                    )
                ).all()
            )
            assert order is not None and wallet is not None
            self.assertEqual(order.status, "processing")
            self.assertTrue(order.needs_reconciliation)
            self.assertEqual(refund_txs, [])
            self.assertEqual(wallet.balance_vnd, 500_000)
            self.assertEqual(len(audits), 2)

    async def test_source_changed_guard_refuses_outbound_call(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-SRC-1",
            confirmation_id="conf-src-1",
            idem_key="idem-src-0001",
        )
        async with self.sessions.begin() as session:
            src = await session.get(SupplierSource, self.source.id)
            assert src is not None
            src.provider_type = "internal_source_v1"

        adapter = _FakeAdapter(purchase_result=PurchaseResult(status="fulfilled"))
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.execute_supplier_purchase(self.scope, order_id)
        self.assertEqual(outcome.status, "needs_attention")
        self.assertEqual(outcome.error_code, "supplier_source_changed")
        self.assertEqual(adapter.purchase_requests, [])

    async def test_reconcile_missing_delivery_keeps_needs_reconciliation(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-REC-1",
            confirmation_id="conf-rec-1",
            idem_key="idem-rec-0001",
            external_order_code="CB-REC-1",
            sp_status="accepted",
            order_status="processing",
        )
        adapter = _FakeAdapter(
            lookup_result=OrderLookupResult(
                found=True,
                external_order_code="CB-REC-1",
                order_status="completed",
                fulfillment_status="fulfilled",
                actual_cost_amount="80000",
                actual_cost_currency="VND",
                actual_cost_vnd=80_000,
            )
        )
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.reconcile_supplier_purchase(self.scope, order_id)
        self.assertEqual(outcome.status, "needs_attention")
        self.assertEqual(outcome.error_code, "supplier_fulfilled_missing_delivery")
        self.assertEqual(adapter.lookup_codes, ["CB-REC-1"])

        async with self.sessions() as session:
            order = await session.get(Order, order_id)
            assert order is not None
            self.assertEqual(order.status, "processing")
            self.assertTrue(order.needs_reconciliation)
            self.assertIsNone(order.delivery_encrypted)

    async def test_reconcile_terminal_failed_marks_order_failed(self) -> None:
        order_id = await self._seed_order(
            order_code="ORD-REC-2",
            confirmation_id="conf-rec-2",
            idem_key="idem-rec-0002",
            external_order_code="CB-REC-2",
            sp_status="accepted",
            order_status="processing",
        )
        adapter = _FakeAdapter(
            lookup_result=OrderLookupResult(
                found=True,
                external_order_code="CB-REC-2",
                order_status="cancelled",
                fulfillment_status="failed",
            )
        )
        coordinator = SupplierOrderCoordinator(
            self.sessions,
            self.cipher,
            adapter_factory=lambda _p, _u, _k: adapter,
        )
        outcome = await coordinator.reconcile_supplier_purchase(self.scope, order_id)
        self.assertEqual(outcome.status, "completed")
        async with self.sessions() as session:
            order = await session.get(Order, order_id)
            sp = await session.scalar(
                select(SupplierPurchase).where(SupplierPurchase.order_id == order_id)
            )
            assert order is not None and sp is not None
            self.assertEqual(order.status, "failed")
            self.assertEqual(sp.status, "rejected")
