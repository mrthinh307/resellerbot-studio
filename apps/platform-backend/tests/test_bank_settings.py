from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

import httpx
from db_helpers import prepare_test_database
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.admin_api.banking import install_banking_routes
from resellerbot_studio.db.banking import (
    BankAccountInUseError,
    BankingError,
    BankSettingsConflictError,
    get_bank_settings,
    normalize_bank_account,
    save_bank_settings,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.store_audit import list_store_audit
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.topups import create_topup


class BankSettingsTests(IsolatedAsyncioTestCase):
    async def _setup(self, filename: str):
        url = await prepare_test_database(self, filename)
        engine_cm = database_engine(url)
        engine = await engine_cm.__aenter__()
        self.addAsyncCleanup(engine_cm.__aexit__, None, None, None)
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cipher = SecretCipher(generate_encryption_key())

        platform = PlatformRepository(sessions)
        await platform.create_tenant_with_owner(
            name="Tenant B",
            slug="tenant-b",
            max_bots=2,
            owner_email="ownerb@example.test",
            owner_password_hash="hash",
            owner_display_name="Owner B",
        )
        _, bot2 = await platform.create_bot(
            2,
            name="Bot B",
            slug="bot-b",
            bot_token_encrypted=None,
            owner_telegram_id=None,
            status="active",
            webhook_secret="tg-secret-b",
        )
        assert bot2 is not None
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="1")
        scope2 = StoreScope(bot_id=bot2.bot.id, tenant_id=2, actor_kind="admin_web", actor_id="2")
        return sessions, cipher, scope1, scope2

    def test_normalize_bank_account_preserves_leading_zeros(self) -> None:
        self.assertEqual(normalize_bank_account(" vcb ", "0012 3456-78"), "VCB:0012345678")
        self.assertIsNone(normalize_bank_account("", "0012345678"))
        self.assertIsNone(normalize_bank_account("VCB", "   "))
        self.assertIsNone(normalize_bank_account("VCB", "---"))

    async def test_write_only_secret_preserve_clear_and_audit(self) -> None:
        sessions, cipher, scope1, _ = await self._setup("bank_settings_secret.db")
        raw_secret = "super-secret-webhook-key-123"

        async with sessions() as session:
            default_view = await get_bank_settings(
                session, scope1, public_webhook_base_url="https://hooks.example.test/"
            )
            self.assertFalse(default_view.is_enabled)
            self.assertFalse(default_view.has_webhook_secret)
            self.assertEqual(default_view.version, 0)
            self.assertEqual(
                default_view.webhook_url,
                "https://hooks.example.test/webhooks/bank/sepay/1",
            )
            self.assertFalse(hasattr(default_view, "webhook_secret"))

        # Create with secret and leading zero account number.
        async with sessions.begin() as session:
            saved = await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="vcb",
                account_number="001234567890",
                account_name="CONG TY DEMO",
                webhook_secret=raw_secret,
                is_enabled=True,
                actor_user_id=1,
            )
            self.assertEqual(saved.version, 1)
            self.assertTrue(saved.has_webhook_secret)
            self.assertTrue(saved.is_enabled)
            self.assertEqual(saved.account_number, "001234567890")
            self.assertEqual(saved.bank_code, "VCB")

        # Update with blank secret preserves existing secret.
        async with sessions.begin() as session:
            updated = await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=1,
                environment="test",
                bank_code="VCB",
                account_number="001234567890",
                account_name="CONG TY DEMO UPDATED",
                webhook_secret="   ",
                is_enabled=True,
                actor_user_id=1,
            )
            self.assertEqual(updated.version, 2)
            self.assertTrue(updated.has_webhook_secret)
            self.assertEqual(updated.account_name, "CONG TY DEMO UPDATED")

        # Clearing secret while enabled must fail.
        with self.assertRaises(BankingError) as ctx:
            async with sessions.begin() as session:
                await save_bank_settings(
                    session,
                    scope1,
                    cipher,
                    expected_version=2,
                    environment="test",
                    bank_code="VCB",
                    account_number="001234567890",
                    account_name="CONG TY DEMO UPDATED",
                    clear_webhook_secret=True,
                    is_enabled=True,
                    actor_user_id=1,
                )
        self.assertEqual(ctx.exception.code, "bank_settings_incomplete")

        # Clearing secret while disabled succeeds.
        async with sessions.begin() as session:
            cleared = await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=2,
                environment="test",
                bank_code="VCB",
                account_number="001234567890",
                account_name="CONG TY DEMO UPDATED",
                clear_webhook_secret=True,
                is_enabled=False,
                actor_user_id=1,
            )
            self.assertEqual(cleared.version, 3)
            self.assertFalse(cleared.has_webhook_secret)
            self.assertFalse(cleared.is_enabled)

        # Audit entries must never contain raw secret value.
        async with sessions() as session:
            events = await list_store_audit(session, scope1.bot_id)
            self.assertGreaterEqual(len(events), 2)
            for event in events:
                self.assertNotIn(raw_secret, event.action)
                self.assertNotIn(raw_secret, event.reason_code)
                self.assertNotIn(raw_secret, event.entity_id)

    async def test_stale_version_conflict(self) -> None:
        sessions, cipher, scope1, _ = await self._setup("bank_settings_version.db")
        async with sessions.begin() as session:
            await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="ACB",
                account_number="000999888",
                account_name="SHOP A",
                webhook_secret="sec-a",
                is_enabled=False,
                actor_user_id=1,
            )

        with self.assertRaises(BankSettingsConflictError):
            async with sessions.begin() as session:
                await save_bank_settings(
                    session,
                    scope1,
                    cipher,
                    expected_version=0,
                    environment="test",
                    bank_code="ACB",
                    account_number="000999888",
                    account_name="SHOP A STALE",
                    webhook_secret="sec-b",
                    is_enabled=False,
                    actor_user_id=1,
                )

    async def test_duplicate_account_across_bots_rejected(self) -> None:
        sessions, cipher, scope1, scope2 = await self._setup("bank_settings_unique.db")
        async with sessions.begin() as session:
            await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=0,
                environment="live",
                bank_code="MB",
                account_number="0123456789",
                account_name="SHOP 1",
                webhook_secret="sec-1",
                is_enabled=True,
                actor_user_id=1,
            )

        with self.assertRaises(BankAccountInUseError):
            async with sessions.begin() as session:
                await save_bank_settings(
                    session,
                    scope2,
                    cipher,
                    expected_version=0,
                    environment="live",
                    bank_code="mb",
                    account_number="0123 456 789",
                    account_name="SHOP 2",
                    webhook_secret="sec-2",
                    is_enabled=True,
                    actor_user_id=2,
                )

        # Same account in a different environment is allowed.
        async with sessions.begin() as session:
            saved_test = await save_bank_settings(
                session,
                scope2,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="MB",
                account_number="0123456789",
                account_name="SHOP 2 TEST",
                webhook_secret="sec-2",
                is_enabled=True,
                actor_user_id=2,
            )
            self.assertEqual(saved_test.environment, "test")

    async def test_cannot_switch_account_with_pending_topup(self) -> None:
        sessions, cipher, scope1, _ = await self._setup("bank_settings_pending_block.db")
        async with sessions.begin() as session:
            await save_bank_settings(
                session,
                scope1,
                cipher,
                expected_version=0,
                environment="test",
                bank_code="VCB",
                account_number="0011223344",
                account_name="SHOP 1",
                webhook_secret="sec-1",
                is_enabled=True,
                actor_user_id=1,
            )

        await create_topup(
            sessions,
            scope1,
            9001,
            expected_vnd=50_000,
            request_key="req-switch-block",
        )

        with self.assertRaises(BankSettingsConflictError):
            async with sessions.begin() as session:
                await save_bank_settings(
                    session,
                    scope1,
                    cipher,
                    expected_version=1,
                    environment="test",
                    bank_code="TCB",
                    account_number="9988776655",
                    account_name="SHOP 1 NEW",
                    webhook_secret=None,
                    is_enabled=True,
                    actor_user_id=1,
                )

    async def test_bank_settings_api_write_only_and_cross_bot_404(self) -> None:
        sessions, cipher, _, _ = await self._setup("bank_settings_api.db")
        async with sessions() as session:
            bot1 = await session.get(BotInstance, 1)
            assert bot1 is not None

        app = FastAPI()
        app.state.sessions = sessions
        app.state.cipher = cipher

        async def fake_active_bot():
            return bot1

        async def fake_session(_request, _auth):
            return SimpleNamespace(user_id=1, role="super_admin", tenant_id=1)

        app.state.admin_auth = None
        install_banking_routes(
            app,
            "/api/admin",
            fake_active_bot,
            public_webhook_base_url="https://api.example.test",
            resolve_session=fake_session,
        )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            r_get = await client.get("/api/admin/bots/1/bank-settings")
            self.assertEqual(r_get.status_code, 200)
            self.assertEqual(r_get.headers.get("cache-control"), "no-store")
            self.assertEqual(r_get.json()["version"], 0)
            self.assertNotIn("webhook_secret", r_get.json())

            r_put = await client.put(
                "/api/admin/bots/1/bank-settings",
                json={
                    "expected_version": 0,
                    "environment": "test",
                    "bank_code": "vcb",
                    "account_number": "0011223344",
                    "account_name": "DEMO SHOP",
                    "webhook_secret": "top-secret-value",
                    "is_enabled": True,
                },
            )
            self.assertEqual(r_put.status_code, 200)
            body = r_put.json()
            self.assertEqual(body["version"], 1)
            self.assertTrue(body["has_webhook_secret"])
            self.assertEqual(body["account_number"], "0011223344")
            self.assertNotIn("top-secret-value", r_put.text)
            self.assertNotIn("webhook_secret", body)

            # Stale version -> 409
            r_stale = await client.put(
                "/api/admin/bots/1/bank-settings",
                json={
                    "expected_version": 0,
                    "environment": "test",
                    "bank_code": "vcb",
                    "account_number": "0011223344",
                    "account_name": "STALE",
                    "is_enabled": True,
                },
            )
            self.assertEqual(r_stale.status_code, 409)

            # Cross-bot -> 404
            r_other = await client.get("/api/admin/bots/2/bank-settings")
            self.assertEqual(r_other.status_code, 404)
