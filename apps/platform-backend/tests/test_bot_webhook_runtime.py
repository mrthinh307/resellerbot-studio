import asyncio
from collections.abc import Callable
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramUnauthorizedError
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMyCommands,
    DeleteWebhook,
    GetMe,
    GetUpdates,
    SendMessage,
    SetChatMenuButton,
    SetMyCommands,
    SetWebhook,
)
from aiogram.types import BotFullInfo, Update
from db_helpers import prepare_test_database
from fastapi import HTTPException
from pwdlib import PasswordHash
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import __main__ as cli_main
from resellerbot_studio import config as app_config
from resellerbot_studio.admin_api.app import TelegramBotIdentity, create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.bot.runtime import BotRuntimeManager, MultiPollingRunner
from resellerbot_studio.db.bot_config import BotConfigRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, BotMenu
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.menu.templates import menu_template
from resellerbot_studio.security import generate_encryption_key
from resellerbot_studio.security.secrets import SecretCipher

ORIGIN = "http://127.0.0.1:3000"
ADMIN_HEADERS = {"Origin": ORIGIN}
ADMIN_EMAIL = "superadmin@example.test"
ADMIN_PASSWORD = "super-admin-passphrase"
OWNER_B_EMAIL = "ownerb@example.test"
OWNER_B_PASSWORD = "owner-b-passphrase"

TOKEN_BOT_1 = "111111:AAH_valid_token_one_12345"
TOKEN_BOT_2 = "222222:AAH_valid_token_two_12345"
TOKEN_BOT_2_ROTATED = "222222:AAH_rotated_token_two_999"
TOKEN_BOT_BAD = "333333:AAH_bad_token_three_12345"


class _FakeBot(Bot):
    def __init__(
        self,
        token: str,
        *,
        behaviors: dict[str, Callable[["_FakeBot", Any], Any]] | None = None,
    ) -> None:
        super().__init__(token)
        self.calls: list[Any] = []
        self.closed = False
        self._behaviors = behaviors if behaviors is not None else {}

    async def __call__(self, method: Any, request_timeout: int | None = None) -> Any:
        self.calls.append(method)
        on_call = self._behaviors.get(self.token)
        if on_call is not None:
            result = on_call(self, method)
            if result is not None:
                return result
        if isinstance(method, GetMe):
            bot_id = int(self.token.split(":", 1)[0])
            return BotFullInfo.model_construct(
                id=bot_id,
                is_bot=True,
                first_name=f"Bot {bot_id}",
                username=f"bot_{bot_id}",
            )
        if isinstance(method, GetUpdates):
            return []
        if isinstance(
            method,
            (
                SetWebhook,
                DeleteWebhook,
                SetMyCommands,
                DeleteMyCommands,
                SetChatMenuButton,
                AnswerCallbackQuery,
            ),
        ):
            return True
        return None


class ConfigAndCliParsingTests(TestCase):
    def test_load_webhook_base_url_validation(self) -> None:
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(app_config, "load_environment"),
        ):
            self.assertIsNone(app_config.load_webhook_base_url())

        with (
            patch.dict("os.environ", {"TELEGRAM_WEBHOOK_BASE_URL": "   "}, clear=True),
            patch.object(app_config, "load_environment"),
        ):
            self.assertIsNone(app_config.load_webhook_base_url())

        with (
            patch.dict(
                "os.environ",
                {"TELEGRAM_WEBHOOK_BASE_URL": "https://bot.example.test/api/"},
                clear=True,
            ),
            patch.object(app_config, "load_environment"),
        ):
            self.assertEqual(app_config.load_webhook_base_url(), "https://bot.example.test/api")

        invalid_values = (
            "/",
            "http://bot.example.test",
            "https://user:pass@bot.example.test",
            "https://bot.example.test?foo=bar",
            "https://bot.example.test#frag",
            "not-a-url",
        )
        for bad_url in invalid_values:
            with (
                self.subTest(bad_url=bad_url),
                patch.dict("os.environ", {"TELEGRAM_WEBHOOK_BASE_URL": bad_url}, clear=True),
                patch.object(app_config, "load_environment"),
                self.assertRaisesRegex(SystemExit, "TELEGRAM_WEBHOOK_BASE_URL"),
            ):
                app_config.load_webhook_base_url()

    def test_load_polling_reconcile_interval_validation(self) -> None:
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(app_config, "load_environment"),
        ):
            self.assertEqual(app_config.load_polling_reconcile_interval(), 15.0)

        with (
            patch.dict("os.environ", {"BOT_RECONCILE_INTERVAL_SECONDS": "5.5"}, clear=True),
            patch.object(app_config, "load_environment"),
        ):
            self.assertEqual(app_config.load_polling_reconcile_interval(), 5.5)

        for bad_interval in ("2.9", "-1", "nan", "inf", "abc"):
            with (
                self.subTest(bad_interval=bad_interval),
                patch.dict(
                    "os.environ", {"BOT_RECONCILE_INTERVAL_SECONDS": bad_interval}, clear=True
                ),
                patch.object(app_config, "load_environment"),
                self.assertRaisesRegex(SystemExit, "BOT_RECONCILE_INTERVAL_SECONDS"),
            ):
                app_config.load_polling_reconcile_interval()

    def test_cli_parse_args(self) -> None:
        default_args = cli_main._parse_args([])
        self.assertIsNone(default_args.bot_id)
        self.assertIsNone(default_args.reconcile_interval)
        self.assertFalse(default_args.legacy_env)

        scoped_args = cli_main._parse_args(
            ["--bot-id", "2", "--reconcile-interval", "4.5", "--legacy-env"]
        )
        self.assertEqual(scoped_args.bot_id, 2)
        self.assertEqual(scoped_args.reconcile_interval, 4.5)
        self.assertTrue(scoped_args.legacy_env)

        for invalid_argv in (["--bot-id", "0"], ["--reconcile-interval", "1.0"]):
            with self.subTest(invalid_argv=invalid_argv), self.assertRaises(SystemExit):
                cli_main._parse_args(invalid_argv)


class WebhookAndMultiBotRuntimeTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.admin_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    async def asyncSetUp(self) -> None:
        self.database_url = await prepare_test_database(self, "webhook_runtime.db")
        self.encryption_key = generate_encryption_key()
        self.cipher = SecretCipher(self.encryption_key)
        self.created_bots: dict[str, list[_FakeBot]] = {}
        self.bot_behaviors: dict[str, Callable[[_FakeBot, Any], Any]] = {}

        def bot_factory(token: str) -> _FakeBot:
            bot = _FakeBot(token, behaviors=self.bot_behaviors)
            self.created_bots.setdefault(token, []).append(bot)
            return bot

        self.bot_factory = bot_factory

    def _build_app(
        self,
        *,
        webhook_base_url: str | None = "",
    ):
        verified_tokens = {
            TOKEN_BOT_1: TelegramBotIdentity(telegram_bot_id=111111, username="supermax_test_bot"),
            TOKEN_BOT_2: TelegramBotIdentity(telegram_bot_id=222222, username="beta_test_bot"),
            TOKEN_BOT_2_ROTATED: TelegramBotIdentity(
                telegram_bot_id=222222, username="beta_test_bot"
            ),
            TOKEN_BOT_BAD: TelegramBotIdentity(telegram_bot_id=333333, username="bad_test_bot"),
        }

        async def fake_verifier(token: str) -> TelegramBotIdentity:
            identity = verified_tokens.get(token)
            if identity is None:
                raise HTTPException(400, detail="invalid_bot_token")
            return identity

        settings = AdminSettings(
            owner_id=42,
            email=ADMIN_EMAIL,
            password_hash=self.admin_hash,
            allowed_origins=(ORIGIN,),
            encryption_key=self.encryption_key,
        )
        return create_app(
            settings,
            self.database_url,
            token_verifier=fake_verifier,
            bot_factory=self.bot_factory,
            webhook_base_url=webhook_base_url,
        )

    @staticmethod
    def _start_update(update_id: int, user_id: int = 9001, text: str = "/start") -> dict[str, Any]:
        payload: dict[str, Any] = {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 1760000000,
                "chat": {"id": user_id, "type": "private"},
                "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
                "text": text,
            },
        }
        if text.startswith("/"):
            cmd_len = len(text.split(" ", 1)[0])
            payload["message"]["entities"] = [
                {"offset": 0, "length": cmd_len, "type": "bot_command"}
            ]
        return payload

    @staticmethod
    async def _sign_in(client: httpx.AsyncClient, email: str, password: str) -> None:
        resp = await client.post(
            "/api/admin/session",
            json={"email": email, "password": password},
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 204, resp.text

    @staticmethod
    def _config_payload(shop_name: str, **overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "owner_telegram_id": 777001,
            "shop_name": shop_name,
            "tagline": f"{shop_name} tagline",
            "banner_data_url": None,
            "banner_file_name": None,
            "telegram_support": f"@{shop_name.lower().replace(' ', '_')}_sup",
            "zalo_support": "",
            "custom_support_message": "",
            "channel_link": "",
            "topic_id": "",
            "chat_id_or_username": "",
            "markup_percent": 10,
            "base_currency": "VND",
            "sync_source_notifications": True,
            "require_channel_join": False,
            "restock_notifications": False,
            "broadcast_mirroring": False,
            "owner_order_alerts": True,
            "show_api_key_button": True,
            "completion_templates": None,
        }
        payload.update(overrides)
        return payload

    async def _setup_two_active_bots(self, client: httpx.AsyncClient) -> tuple[str, str]:
        await self._sign_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)

        # Configure and activate Bot #1
        put1 = await client.put(
            "/api/admin/bots/1/config",
            headers=ADMIN_HEADERS,
            json=self._config_payload("Alpha Flagship", bot_token=TOKEN_BOT_1),
        )
        self.assertEqual(put1.status_code, 200)
        verify1 = await client.post("/api/admin/bots/1/verify-token", headers=ADMIN_HEADERS)
        self.assertEqual(verify1.status_code, 200)
        act1 = await client.post("/api/admin/bots/1/activate", headers=ADMIN_HEADERS)
        self.assertEqual(act1.status_code, 200)

        # Create Tenant B + Bot #2
        tenant_resp = await client.post(
            "/api/admin/platform/tenants",
            headers=ADMIN_HEADERS,
            json={
                "name": "Tenant Beta",
                "slug": "tenant-beta",
                "max_bots": 3,
                "owner_display_name": "Beta Owner",
                "owner_email": OWNER_B_EMAIL,
                "owner_password": OWNER_B_PASSWORD,
            },
        )
        self.assertEqual(tenant_resp.status_code, 201)
        tenant_id = tenant_resp.json()["id"]

        bot2_resp = await client.post(
            "/api/admin/bots",
            headers=ADMIN_HEADERS,
            json={
                "name": "Beta Bot",
                "slug": "beta-bot",
                "bot_token": TOKEN_BOT_2,
                "tenant_id": tenant_id,
                "status": "draft",
            },
        )
        self.assertEqual(bot2_resp.status_code, 201)
        bot2_id = bot2_resp.json()["id"]
        self.assertEqual(bot2_id, 2)

        put2 = await client.put(
            f"/api/admin/bots/{bot2_id}/config",
            headers=ADMIN_HEADERS,
            json=self._config_payload("Beta Digital", show_api_key_button=False),
        )
        self.assertEqual(put2.status_code, 200)
        verify2 = await client.post(
            f"/api/admin/bots/{bot2_id}/verify-token", headers=ADMIN_HEADERS
        )
        self.assertEqual(verify2.status_code, 200)
        act2 = await client.post(f"/api/admin/bots/{bot2_id}/activate", headers=ADMIN_HEADERS)
        self.assertEqual(act2.status_code, 200)

        # Flagship Bot #1 starts with webhook_secret=NULL in migration 0005; activate_bot populates it.
        async with database_engine(self.database_url) as engine:
            async with engine.connect() as conn:
                secret1 = await conn.scalar(text("SELECT webhook_secret FROM bots WHERE id = 1"))
                secret2 = await conn.scalar(
                    text("SELECT webhook_secret FROM bots WHERE id = :bot_id"),
                    {"bot_id": bot2_id},
                )
        self.assertTrue(secret1)
        self.assertTrue(secret2)
        return str(secret1), str(secret2)

    async def test_webhook_security_concurrent_dispatch_and_live_config_reload(self) -> None:
        app = self._build_app(webhook_base_url="")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client,
        ):
            # Admin write endpoints still reject requests without Origin
            no_origin_admin = await client.post(
                "/api/admin/session",
                json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            )
            self.assertEqual(no_origin_admin.status_code, 403)
            self.assertEqual(no_origin_admin.json(), {"detail": "origin_not_allowed"})

            # Webhook bypasses Origin check; invalid JSON or non-dict -> 400
            bad_json = await client.post(
                "/webhooks/telegram/1",
                content=b"{bad",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(bad_json.status_code, 400)
            self.assertEqual(bad_json.json(), {"detail": "invalid_update"})

            non_dict = await client.post("/webhooks/telegram/1", json=[1, 2, 3])
            self.assertEqual(non_dict.status_code, 400)
            self.assertEqual(non_dict.json(), {"detail": "invalid_update"})

            # Setup Bot #1 and Bot #2
            secret1, secret2 = await self._setup_two_active_bots(client)

            # Unknown bot -> 404
            missing_bot = await client.post(
                "/webhooks/telegram/999",
                json=self._start_update(1),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret1},
            )
            self.assertEqual(missing_bot.status_code, 404)

            # Wrong or missing secret -> 403
            missing_secret = await client.post(
                "/webhooks/telegram/1",
                json=self._start_update(2),
            )
            self.assertEqual(missing_secret.status_code, 403)
            wrong_secret = await client.post(
                "/webhooks/telegram/1",
                json=self._start_update(3),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret2},
            )
            self.assertEqual(wrong_secret.status_code, 403)

            # Seed isolated user languages + isolated catalogs for Bot #1 and Bot #2
            async with database_engine(self.database_url) as engine:
                sessions = async_sessionmaker(engine)
                # Bot #2 starts blank. Publish a store menu for these catalog checks.
                async with sessions.begin() as session:
                    menu = await session.get(BotMenu, 2)
                    menu.published_config = menu_template("full_store").model_dump()
                    menu.published_version += 1
                await UserRepository(sessions, bot_id=1).set_language(9001, "en")
                await UserRepository(sessions, bot_id=2).set_language(9001, "vi")

            for bot_id, cat_vi, cat_en, prod_vi, prod_en, price in (
                (1, "Danh muc 1", "Alpha Category", "SP Alpha", "Alpha Product", 50_000),
                (2, "Danh muc 2", "Beta Category", "SP Beta", "Beta Product", 99_000),
            ):
                bot_headers = {**ADMIN_HEADERS, "X-Bot-Id": str(bot_id)}
                cat_resp = await client.post(
                    "/api/admin/categories",
                    headers=bot_headers,
                    json={"name_vi": cat_vi, "name_en": cat_en, "sort_order": 1},
                )
                self.assertEqual(cat_resp.status_code, 201)
                cat_id = cat_resp.json()["id"]
                await client.put(
                    f"/api/admin/categories/{cat_id}/visibility",
                    headers=bot_headers,
                    json={"is_visible": True},
                )
                prod_resp = await client.post(
                    "/api/admin/products",
                    headers=bot_headers,
                    json={
                        "category_id": cat_id,
                        "name_vi": prod_vi,
                        "name_en": prod_en,
                        "description_vi": "",
                        "description_en": "",
                        "price_vnd": price,
                        "sort_order": 1,
                    },
                )
                self.assertEqual(prod_resp.status_code, 201)
                prod_id = prod_resp.json()["id"]
                await client.put(
                    f"/api/admin/products/{prod_id}/visibility",
                    headers=bot_headers,
                    json={"is_visible": True},
                )

            # Concurrent webhook dispatch to Bot #1 and Bot #2
            resp1, resp2 = await asyncio.gather(
                client.post(
                    "/webhooks/telegram/1",
                    json=self._start_update(10, user_id=9001, text="/start"),
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret1},
                ),
                client.post(
                    "/webhooks/telegram/2",
                    json=self._start_update(11, user_id=9001, text="/start"),
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret2},
                ),
            )
            self.assertEqual(resp1.status_code, 200)
            self.assertEqual(resp1.json(), {"ok": True})
            self.assertEqual(resp2.status_code, 200)
            self.assertEqual(resp2.json(), {"ok": True})

            bot1_client = self.created_bots[TOKEN_BOT_1][-1]
            bot2_client = self.created_bots[TOKEN_BOT_2][-1]

            bot1_msg = next(c for c in bot1_client.calls if isinstance(c, SendMessage))
            bot2_msg = next(c for c in bot2_client.calls if isinstance(c, SendMessage))
            self.assertIn("Alpha Flagship", bot1_msg.text)
            self.assertIn("Welcome to", bot1_msg.text)  # EN for user 9001 on bot 1
            self.assertIn("Beta Digital", bot2_msg.text)
            self.assertIn("Chào mừng đến với", bot2_msg.text)  # VI for user 9001 on bot 2

            # Verify API key quick-keyboard button visibility follows per-bot config
            bot1_buttons = [btn.text for row in bot1_msg.reply_markup.keyboard for btn in row]
            bot2_buttons = [btn.text for row in bot2_msg.reply_markup.keyboard for btn in row]
            self.assertTrue(any("API" in label for label in bot1_buttons))
            self.assertFalse(any("API" in label for label in bot2_buttons))

            # Verify catalog isolation on /products
            prod1_resp = await client.post(
                "/webhooks/telegram/1",
                json=self._start_update(12, user_id=9001, text="/products"),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret1},
            )
            prod2_resp = await client.post(
                "/webhooks/telegram/2",
                json=self._start_update(13, user_id=9001, text="/products"),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret2},
            )
            self.assertEqual(prod1_resp.status_code, 200)
            self.assertEqual(prod2_resp.status_code, 200)
            bot1_cat_msg = [c for c in bot1_client.calls if isinstance(c, SendMessage)][-1]
            bot2_cat_msg = [c for c in bot2_client.calls if isinstance(c, SendMessage)][-1]
            bot1_cat_buttons = [
                btn.text for row in bot1_cat_msg.reply_markup.inline_keyboard for btn in row
            ]
            bot2_cat_buttons = [
                btn.text for row in bot2_cat_msg.reply_markup.inline_keyboard for btn in row
            ]
            self.assertTrue(any("Alpha Category" in t for t in bot1_cat_buttons))
            self.assertFalse(any("Beta" in t for t in bot1_cat_buttons))
            self.assertTrue(any("Danh muc 2" in t for t in bot2_cat_buttons))
            self.assertFalse(any("Alpha" in t for t in bot2_cat_buttons))

            # Live config reload: update Bot #2 settings via Admin API and dispatch immediately
            live_update = await client.put(
                "/api/admin/bots/2/config",
                headers=ADMIN_HEADERS,
                json=self._config_payload("Beta Reloaded Live", show_api_key_button=True),
            )
            self.assertEqual(live_update.status_code, 200)
            live_webhook = await client.post(
                "/webhooks/telegram/2",
                json=self._start_update(14, user_id=9001, text="/start"),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret2},
            )
            self.assertEqual(live_webhook.status_code, 200)
            latest_bot2_msg = [c for c in bot2_client.calls if isinstance(c, SendMessage)][-1]
            self.assertIn("Beta Reloaded Live", latest_bot2_msg.text)
            latest_bot2_buttons = [
                btn.text for row in latest_bot2_msg.reply_markup.keyboard for btn in row
            ]
            self.assertTrue(any("API" in label for label in latest_bot2_buttons))

            # Pause Bot #2 -> webhook returns 404
            pause_resp = await client.put(
                "/api/admin/bots/2",
                headers=ADMIN_HEADERS,
                json={"name": "Beta Bot", "status": "paused"},
            )
            self.assertEqual(pause_resp.status_code, 200)
            paused_webhook = await client.post(
                "/webhooks/telegram/2",
                json=self._start_update(15, user_id=9001, text="/start"),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret2},
            )
            self.assertEqual(paused_webhook.status_code, 404)

    async def test_webhook_returns_503_when_encrypted_token_cannot_be_decrypted(self) -> None:
        app = self._build_app(webhook_base_url="")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client,
        ):
            secret1, _ = await self._setup_two_active_bots(client)
            async with database_engine(self.database_url) as engine:
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "UPDATE bots SET bot_token_encrypted = 'corrupted-ciphertext' WHERE id = 1"
                        )
                    )

            resp = await client.post(
                "/webhooks/telegram/1",
                json=self._start_update(20),
                headers={"X-Telegram-Bot-Api-Secret-Token": secret1},
            )
            self.assertEqual(resp.status_code, 503)

    async def test_runtime_sync_endpoint_isolation_webhooks_and_errors(self) -> None:
        app = self._build_app(webhook_base_url="https://hooks.example.test")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client,
        ):
            # Setup active bots with webhook_base_url configured (activate_bot runs best-effort sync)
            _, secret2 = await self._setup_two_active_bots(client)

            # Verify activate_bot best-effort sync configured webhook for Bot #2
            bot2_calls = self.created_bots[TOKEN_BOT_2][-1].calls
            set_wh_calls = [c for c in bot2_calls if isinstance(c, SetWebhook)]
            self.assertTrue(set_wh_calls)
            self.assertEqual(set_wh_calls[-1].url, "https://hooks.example.test/webhooks/telegram/2")
            self.assertEqual(set_wh_calls[-1].secret_token, secret2)

            # Create a bot with no token (draft) -> runtime sync returns all False
            no_token_bot = await client.post(
                "/api/admin/bots",
                headers=ADMIN_HEADERS,
                json={"name": "No Token", "slug": "no-token", "status": "draft"},
            )
            self.assertEqual(no_token_bot.status_code, 201)
            no_token_id = no_token_bot.json()["id"]
            sync_no_token = await client.post(
                f"/api/admin/bots/{no_token_id}/runtime/sync",
                headers=ADMIN_HEADERS,
            )
            self.assertEqual(sync_no_token.status_code, 200)
            self.assertEqual(
                sync_no_token.json(),
                {
                    "bot_id": no_token_id,
                    "status": "draft",
                    "commands_synced": False,
                    "webhook_configured": False,
                    "webhook_deleted": False,
                },
            )

            # Explicit runtime sync for active Bot #2
            sync2 = await client.post("/api/admin/bots/2/runtime/sync", headers=ADMIN_HEADERS)
            self.assertEqual(sync2.status_code, 200)
            self.assertEqual(
                sync2.json(),
                {
                    "bot_id": 2,
                    "status": "active",
                    "commands_synced": True,
                    "webhook_configured": True,
                    "webhook_deleted": False,
                },
            )
            # A newly created bot has no published commands in any language.
            self.assertFalse(any(isinstance(c, SetMyCommands) for c in bot2_calls))
            self.assertEqual(
                {c.language_code for c in bot2_calls if isinstance(c, DeleteMyCommands)},
                {None, "vi", "en"},
            )

            # Cross-tenant isolation: Owner B cannot sync Bot #1 (belongs to Tenant 1)
            owner_b_client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=ORIGIN
            )
            async with owner_b_client:
                await self._sign_in(owner_b_client, OWNER_B_EMAIL, OWNER_B_PASSWORD)
                cross_sync = await owner_b_client.post(
                    "/api/admin/bots/1/runtime/sync",
                    headers=ADMIN_HEADERS,
                )
                self.assertEqual(cross_sync.status_code, 404)
                self.assertEqual(cross_sync.json(), {"detail": "bot_not_found"})

            # Pause Bot #2 -> deletes webhook cleanly
            pause2 = await client.put(
                "/api/admin/bots/2",
                headers=ADMIN_HEADERS,
                json={"name": "Beta Bot", "status": "paused"},
            )
            self.assertEqual(pause2.status_code, 200)
            sync_paused = await client.post("/api/admin/bots/2/runtime/sync", headers=ADMIN_HEADERS)
            self.assertEqual(sync_paused.status_code, 200)
            self.assertEqual(
                sync_paused.json(),
                {
                    "bot_id": 2,
                    "status": "paused",
                    "commands_synced": False,
                    "webhook_configured": False,
                    "webhook_deleted": True,
                },
            )

            # Telegram error mappings on runtime/sync + best-effort resilience on activate
            def raise_unauthorized(_bot: _FakeBot, method: Any) -> Any:
                if isinstance(method, DeleteMyCommands):
                    raise TelegramUnauthorizedError(method=method, message="Unauthorized")
                return None

            def raise_network(_bot: _FakeBot, method: Any) -> Any:
                if isinstance(method, DeleteMyCommands):
                    raise TelegramNetworkError(method=method, message="Timeout")
                return None

            # Re-activate Bot #2 even when Telegram network is unreachable (best-effort must not fail)
            self.bot_behaviors[TOKEN_BOT_2] = raise_network
            reactivate = await client.post("/api/admin/bots/2/activate", headers=ADMIN_HEADERS)
            self.assertEqual(reactivate.status_code, 200)

            sync_network_err = await client.post(
                "/api/admin/bots/2/runtime/sync", headers=ADMIN_HEADERS
            )
            self.assertEqual(sync_network_err.status_code, 502)
            self.assertEqual(sync_network_err.json(), {"detail": "telegram_unreachable"})

            self.bot_behaviors[TOKEN_BOT_2] = raise_unauthorized
            sync_unauth_err = await client.post(
                "/api/admin/bots/2/runtime/sync", headers=ADMIN_HEADERS
            )
            self.assertEqual(sync_unauth_err.status_code, 400)
            self.assertEqual(sync_unauth_err.json(), {"detail": "invalid_bot_token"})

    async def test_menu_sync_retries_partial_failure_without_touching_webhooks(self) -> None:
        app = self._build_app(webhook_base_url="https://hooks.example.test")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client,
            database_engine(self.database_url) as engine,
        ):
            await self._setup_two_active_bots(client)
            runtime = app.state.bot_runtime
            sessions = async_sessionmaker(engine)
            bot1, bot2 = (self.created_bots[token][-1] for token in (TOKEN_BOT_1, TOKEN_BOT_2))
            bot1.calls.clear()
            bot2.calls.clear()
            async with sessions.begin() as session:
                menu = await session.get(BotMenu, 2)
                self.assertEqual(menu.commands_synced_version, 1)
                menu.published_config = menu_template("full_store").model_dump()
                menu.published_version = 2

            self.assertFalse(await runtime.sync_menu_commands(2, tenant_id=1))
            self.assertFalse(bot2.calls)

            def fail_second_language(_bot: _FakeBot, method: Any) -> Any:
                if isinstance(method, SetMyCommands) and method.language_code == "vi":
                    raise TelegramNetworkError(method=method, message="offline")
                return None

            self.bot_behaviors[TOKEN_BOT_2] = fail_second_language
            await runtime.reconcile_menu_commands_once()
            async with sessions() as session:
                self.assertNotEqual((await session.get(BotMenu, 2)).commands_synced_version, 2)
            self.assertEqual([c.language_code for c in bot2.calls], [None, "vi"])
            bot2.calls.clear()
            self.bot_behaviors.clear()
            await runtime.reconcile_menu_commands_once()
            await runtime.reconcile_menu_commands_once()
            async with sessions() as session:
                self.assertEqual((await session.get(BotMenu, 2)).commands_synced_version, 2)
            self.assertFalse(bot1.calls)
            self.assertEqual(len(bot2.calls), 4)
            self.assertIsInstance(bot2.calls[-1], SetChatMenuButton)
            self.assertEqual([c.language_code for c in bot2.calls[:-1]], [None, "vi", "en"])
            for call in bot2.calls[:-1]:
                names = {command.command for command in call.commands}
                self.assertIn("products", names)
                self.assertNotIn("api", names)

            # Reset restores the API command even though the menu version is unchanged.
            await app.state.bot_config.reset_bot_settings(2)
            async with sessions() as session:
                self.assertIsNone((await session.get(BotMenu, 2)).commands_synced_version)
            await runtime.reconcile_menu_commands_once()
            self.assertIn("api", {command.command for command in bot2.calls[-2].commands})

    async def test_legacy_env_refreshes_changed_menu_and_only_certifies_verified_bot(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            repo = BotConfigRepository(sessions)
            async with sessions.begin() as session:
                target = await session.get(BotInstance, 1)
                target.status = "active"
                target.bot_token_encrypted = self.cipher.encrypt(TOKEN_BOT_1)
                target.telegram_bot_id = 111111

            async with _FakeBot(TOKEN_BOT_1) as bot:
                signature = await cli_main._refresh_legacy_menu(bot, repo)
                self.assertIsInstance(bot.calls[0], SetMyCommands)
                bot.calls.clear()
                await cli_main._refresh_legacy_menu(bot, repo, signature)
                self.assertFalse(bot.calls)
                async with sessions.begin() as session:
                    menu = await session.get(BotMenu, 1)
                    self.assertEqual(menu.commands_synced_version, 0)
                    menu.published_config = menu_template("blank").model_dump()
                    menu.published_version = 1
                await cli_main._refresh_legacy_menu(bot, repo, signature)
                self.assertIsInstance(bot.calls[0], DeleteMyCommands)
                async with sessions.begin() as session:
                    menu = await session.get(BotMenu, 1)
                    self.assertEqual(menu.commands_synced_version, 1)
                    menu.commands_synced_version = None
            async with _FakeBot(TOKEN_BOT_2) as other_bot:
                await cli_main._refresh_legacy_menu(other_bot, repo)
                self.assertFalse(other_bot.calls)
                async with sessions() as session:
                    self.assertIsNone((await session.get(BotMenu, 1)).commands_synced_version)

    async def test_stale_telegram_write_leaves_latest_menu_pending_for_reconciliation(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            async with sessions.begin() as session:
                target = await session.get(BotInstance, 1)
                target.status = "active"
                target.bot_token_encrypted = self.cipher.encrypt(TOKEN_BOT_1)

            class PublishDuringSync(_FakeBot):
                async def __call__(self, method: Any, request_timeout: int | None = None) -> Any:
                    if isinstance(method, SetMyCommands) and method.language_code == "vi":
                        async with sessions.begin() as session:
                            menu = await session.get(BotMenu, 1)
                            menu.published_config = menu_template("blank").model_dump()
                            menu.published_version = 1
                            # A different process has already sent the newer commands.
                            menu.commands_synced_version = 1
                    return await super().__call__(method, request_timeout)

            bot = PublishDuringSync(TOKEN_BOT_1)
            runtime = BotRuntimeManager(sessions, self.cipher, bot_factory=lambda token: bot)
            self.addAsyncCleanup(runtime.close)
            self.assertFalse(await runtime.sync_menu_commands(1))
            async with sessions() as session:
                self.assertIsNone((await session.get(BotMenu, 1)).commands_synced_version)
            await runtime.reconcile_menu_commands_once()
            self.assertEqual(bot.calls[-1].menu_button.type, "default")
            async with sessions.begin() as session:
                self.assertEqual((await session.get(BotMenu, 1)).commands_synced_version, 1)
                target = await session.get(BotInstance, 1)
                target.status = "paused"
            bot.calls.clear()
            self.assertFalse(await runtime.sync_menu_commands(1))
            self.assertFalse(bot.calls)

    async def test_command_failure_at_start_keeps_polling_and_retries(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            async with sessions.begin() as session:
                bot = await session.get(BotInstance, 1)
                bot.status = "active"
                bot.bot_token_encrypted = self.cipher.encrypt(TOKEN_BOT_1)
            polling = asyncio.Event()

            class FailFirstRegistration(_FakeBot):
                async def __call__(self, method: Any, request_timeout: int | None = None):
                    if isinstance(method, SetMyCommands) and not polling.is_set():
                        raise TelegramBadRequest(method=method, message="Commands unavailable")
                    if isinstance(method, GetUpdates):
                        polling.set()
                        await asyncio.Event().wait()
                    return await super().__call__(method, request_timeout)

            runner = MultiPollingRunner(sessions, self.cipher, bot_factory=FailFirstRegistration)
            try:
                await runner.reconcile_once()
                await asyncio.wait_for(polling.wait(), timeout=5)
                async with sessions() as session:
                    self.assertIsNone((await session.get(BotMenu, 1)).commands_synced_version)
                await runner.reconcile_once()
                async with sessions() as session:
                    self.assertEqual((await session.get(BotMenu, 1)).commands_synced_version, 0)
            finally:
                await runner.stop()

    async def test_multi_polling_runner_reconciliation_and_isolation(self) -> None:
        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            repo = BotConfigRepository(sessions)

            # Seed Bot #1 as active with TOKEN_BOT_1 and Bot #2 as draft
            await repo.save_bot_config(
                1,
                owner_telegram_id=42,
                bot_token_encrypted=self.cipher.encrypt(TOKEN_BOT_1),
                update_token=True,
                shop_name="Flagship Poll",
                tagline="",
                banner_data_url=None,
                banner_file_name=None,
                telegram_support="@sup1",
                zalo_support="",
                custom_support_message="",
                channel_link="",
                topic_id="",
                chat_id_or_username="",
                markup_percent=None,
                base_currency="VND",
                sync_source_notifications=True,
                require_channel_join=False,
                restock_notifications=False,
                broadcast_mirroring=False,
                owner_order_alerts=True,
                show_api_key_button=True,
                completion_templates=None,
            )
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE bots SET telegram_bot_id = 111111, status = 'active' WHERE id = 1")
                )
                await conn.execute(
                    text(
                        "INSERT INTO bots "
                        "(tenant_id, name, slug, bot_token_encrypted, telegram_bot_id, status, enabled_modules) "
                        "VALUES (1, 'Draft Poll', 'draft-poll', :tok, 222222, 'draft', '[\"store\"]')"
                    ),
                    {"tok": self.cipher.encrypt(TOKEN_BOT_2)},
                )

            poll_ticks: dict[str, asyncio.Event] = {
                TOKEN_BOT_1: asyncio.Event(),
                TOKEN_BOT_2: asyncio.Event(),
                TOKEN_BOT_2_ROTATED: asyncio.Event(),
            }
            queued_updates: dict[str, list[Update]] = {
                TOKEN_BOT_1: [Update.model_validate(self._start_update(101, user_id=5001))],
                TOKEN_BOT_2: [],
                TOKEN_BOT_2_ROTATED: [],
            }

            # Use a slight sleep in GetUpdates when empty so tasks stay alive cleanly
            class _AsyncFakeBot(_FakeBot):
                async def __call__(self, method: Any, request_timeout: int | None = None) -> Any:
                    if isinstance(method, GetUpdates):
                        self.calls.append(method)
                        poll_ticks[self.token].set()
                        items = list(queued_updates.get(self.token, []))
                        queued_updates[self.token] = []
                        if items:
                            return items
                        await asyncio.sleep(0.02)
                        return []
                    return await super().__call__(method, request_timeout=request_timeout)

            runner = MultiPollingRunner(
                sessions,
                self.cipher,
                reconcile_interval=3.0,
                bot_factory=lambda token: self._record_custom_bot(
                    _AsyncFakeBot(token, behaviors=self.bot_behaviors), token
                ),
                poll_timeout=1,
            )
            try:
                await runner.reconcile_once()
                await asyncio.wait_for(poll_ticks[TOKEN_BOT_1].wait(), timeout=5.0)
                self.assertEqual(runner.running_bot_ids, {1})

                # Wait for update 101 to finish DB context loading and send reply
                for _ in range(250):
                    if any(
                        isinstance(c, SendMessage) for c in self.created_bots[TOKEN_BOT_1][-1].calls
                    ):
                        break
                    await asyncio.sleep(0.02)
                bot1_replies = [
                    c
                    for c in self.created_bots[TOKEN_BOT_1][-1].calls
                    if isinstance(c, SendMessage)
                ]
                self.assertTrue(bot1_replies)
                self.assertIn("Flagship Poll", bot1_replies[0].text)

                # A publish changes the commands without restarting an active worker.
                async with sessions.begin() as session:
                    menu = await session.get(BotMenu, 1)
                    self.assertEqual(menu.commands_synced_version, 0)
                    menu.published_config = menu_template("blank").model_dump()
                    menu.published_version = 1
                await runner.reconcile_once()
                await runner.reconcile_once()
                self.assertEqual(len(self.created_bots[TOKEN_BOT_1]), 1)
                deleted = [
                    c.language_code
                    for c in self.created_bots[TOKEN_BOT_1][-1].calls
                    if isinstance(c, DeleteMyCommands)
                ]
                self.assertEqual(deleted, [None, "vi", "en"])
                async with sessions() as session:
                    self.assertEqual((await session.get(BotMenu, 1)).commands_synced_version, 1)

                # Activate Bot #2 -> reconcile_once starts Bot #2
                async with engine.begin() as conn:
                    await conn.execute(text("UPDATE bots SET status = 'active' WHERE id = 2"))
                await runner.reconcile_once()
                await asyncio.wait_for(poll_ticks[TOKEN_BOT_2].wait(), timeout=5.0)
                self.assertEqual(runner.running_bot_ids, {1, 2})

                # Change show_api_key_button on Bot #2 -> re-registers commands without restarting polling
                bot2_count_before = len(self.created_bots[TOKEN_BOT_2])
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO bot_settings (bot_id, shop_name, show_api_key_button, completion_templates) "
                            "VALUES (2, 'Bot 2', false, '{}')"
                        )
                    )
                await runner.reconcile_once()
                self.assertEqual(len(self.created_bots[TOKEN_BOT_2]), bot2_count_before)
                bot2_cmd_calls = [
                    c
                    for c in self.created_bots[TOKEN_BOT_2][-1].calls
                    if isinstance(c, SetMyCommands)
                ]
                self.assertNotIn("api", {cmd.command for cmd in bot2_cmd_calls[-1].commands})

                # Rotate Bot #2 token -> restarts task with new token
                async with engine.begin() as conn:
                    await conn.execute(
                        text("UPDATE bots SET bot_token_encrypted = :tok WHERE id = 2"),
                        {"tok": self.cipher.encrypt(TOKEN_BOT_2_ROTATED)},
                    )
                await runner.reconcile_once()
                await asyncio.wait_for(poll_ticks[TOKEN_BOT_2_ROTATED].wait(), timeout=5.0)
                self.assertEqual(runner.running_bot_ids, {1, 2})

                # Pause Bot #2 -> stops Bot #2 task while Bot #1 continues running
                async with engine.begin() as conn:
                    await conn.execute(text("UPDATE bots SET status = 'paused' WHERE id = 2"))
                await runner.reconcile_once()
                self.assertEqual(runner.running_bot_ids, {1})

                # Unauthorized error on Bot #3 exits Bot #3 cleanly without respawn loop or killing Bot #1
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO bots "
                            "(tenant_id, name, slug, bot_token_encrypted, telegram_bot_id, status, enabled_modules) "
                            "VALUES (1, 'Bad Bot', 'bad-bot', :tok, 333333, 'active', '[\"store\"]')"
                        ),
                        {"tok": self.cipher.encrypt(TOKEN_BOT_BAD)},
                    )

                def _unauth_on_me(_bot: _FakeBot, method: Any) -> Any:
                    if isinstance(method, GetMe):
                        raise TelegramUnauthorizedError(method=method, message="Unauthorized")
                    return None

                self.bot_behaviors[TOKEN_BOT_BAD] = _unauth_on_me
                await runner.reconcile_once()
                # Give Bot #3 task a moment to fail and exit
                for _ in range(150):
                    if 3 not in runner.running_bot_ids:
                        break
                    await asyncio.sleep(0.02)
                self.assertEqual(runner.running_bot_ids, {1})

                # Re-reconciling with same invalid token does not respawn Bot #3
                bad_attempts_before = len(self.created_bots.get(TOKEN_BOT_BAD, []))
                await runner.reconcile_once()
                self.assertEqual(len(self.created_bots.get(TOKEN_BOT_BAD, [])), bad_attempts_before)
                self.assertEqual(runner.running_bot_ids, {1})
            finally:
                await runner.stop()

    def _record_custom_bot(self, bot: _FakeBot, token: str) -> _FakeBot:
        self.created_bots.setdefault(token, []).append(bot)
        return bot
