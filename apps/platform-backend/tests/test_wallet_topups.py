from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.banking import TopupError, save_bank_settings
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.wallets import get_wallet
from resellerbot_studio.security.secrets import SecretCipher, generate_encryption_key
from resellerbot_studio.store.scope import StoreScope
from resellerbot_studio.store.topups import TOPUP_TTL_SECONDS, create_topup, get_topup_status


class WalletTopupsTests(IsolatedAsyncioTestCase):
    async def _setup(self, filename: str, *, enable_bank: bool = True):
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
            webhook_secret="tg-b",
        )
        assert bot2 is not None
        scope1 = StoreScope(bot_id=1, tenant_id=1, actor_kind="customer", actor_id="123456789")
        scope2 = StoreScope(
            bot_id=bot2.bot.id, tenant_id=2, actor_kind="customer", actor_id="123456789"
        )

        if enable_bank:
            async with sessions.begin() as session:
                await save_bank_settings(
                    session,
                    scope1,
                    cipher,
                    expected_version=0,
                    environment="test",
                    bank_code="VCB",
                    account_number="001234567890",
                    account_name="SHOP ONE",
                    webhook_secret="secret-1",
                    is_enabled=True,
                    actor_user_id=1,
                )
        return sessions, cipher, scope1, scope2

    async def test_create_topup_code_format_and_expiry(self) -> None:
        sessions, _, scope1, _ = await self._setup("topup_create.db")
        now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
        user_id = 123456789

        instructions = await create_topup(
            sessions,
            scope1,
            user_id,
            expected_vnd=150_000,
            request_key="req-1",
            now=now,
        )
        self.assertFalse(instructions.replayed)
        self.assertEqual(instructions.expected_vnd, 150_000)
        self.assertEqual(instructions.status, "pending")
        self.assertEqual(instructions.account_number, "001234567890")
        self.assertEqual(instructions.bank_code, "VCB")
        self.assertEqual(instructions.account_name, "SHOP ONE")
        self.assertEqual(
            instructions.expires_at.astimezone(UTC)
            if instructions.expires_at.tzinfo
            else instructions.expires_at.replace(tzinfo=UTC),
            now + timedelta(seconds=TOPUP_TTL_SECONDS),
        )
        self.assertRegex(instructions.full_code, r"^NP[A-HJ-NP-Z2-9]{16}$")
        self.assertNotIn(str(user_id), instructions.full_code)

        async with sessions() as session:
            wallet = await get_wallet(session, scope1, user_id)
            assert wallet is not None
            self.assertTrue(instructions.full_code.startswith(f"NP{wallet.deposit_code}"))

    async def test_idempotent_replay_and_cross_bot_isolation(self) -> None:
        sessions, _, scope1, scope2 = await self._setup("topup_idem.db")
        user_id = 555666777

        first = await create_topup(
            sessions, scope1, user_id, expected_vnd=50_000, request_key="idem-key-1"
        )
        replay = await create_topup(
            sessions, scope1, user_id, expected_vnd=50_000, request_key="idem-key-1"
        )
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.topup_id, first.topup_id)
        self.assertEqual(replay.full_code, first.full_code)

        # Different user reusing same request_key must fail.
        with self.assertRaises(TopupError):
            await create_topup(
                sessions, scope1, 999888777, expected_vnd=50_000, request_key="idem-key-1"
            )

        # Different amount on same request_key must fail.
        with self.assertRaises(TopupError):
            await create_topup(
                sessions, scope1, user_id, expected_vnd=60_000, request_key="idem-key-1"
            )

        # Status lookup is strictly scoped to (bot_id, user_id).
        found = await get_topup_status(sessions, scope1, user_id, first.full_code.lower())
        assert found is not None
        self.assertEqual(found.topup_id, first.topup_id)
        self.assertIsNone(await get_topup_status(sessions, scope1, 999888777, first.full_code))
        self.assertIsNone(await get_topup_status(sessions, scope2, user_id, first.full_code))

    async def test_rejects_disabled_bank_and_invalid_amounts(self) -> None:
        sessions, _, scope1, _ = await self._setup("topup_disabled.db", enable_bank=False)
        with self.assertRaises(TopupError) as ctx:
            await create_topup(sessions, scope1, 1001, expected_vnd=50_000, request_key="r1")
        self.assertEqual(ctx.exception.code, "bank_topup_disabled")

        for bad_amount in (0, -100, True, 100.5, 2**63):
            with self.assertRaises(TopupError) as err:
                await create_topup(
                    sessions,
                    scope1,
                    1001,
                    expected_vnd=bad_amount,  # type: ignore[arg-type]
                    request_key=f"bad-{bad_amount}",
                )
            self.assertEqual(err.exception.code, "invalid_amount")
