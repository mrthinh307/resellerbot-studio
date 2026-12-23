import asyncio
import base64
from http.cookiejar import CookieJar
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase

from alembic import command
from alembic.config import Config
from db_helpers import prepare_sync_test_database, prepare_test_database
from e2e_app_factory import _e2e_token_verifier
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import config as app_config
from resellerbot_studio.admin_api.app import TelegramBotIdentity, create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.db.bot_config import (
    DEFAULT_COMPLETION_TEMPLATES,
    BotActivateStatus,
    BotConfigRepository,
    normalize_completion_templates,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.security import generate_encryption_key
from resellerbot_studio.security.secrets import SecretCipher

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
ADMIN_EMAIL = "superadmin@example.test"
ADMIN_PASSWORD = "super-admin-passphrase"
OWNER_A_EMAIL = "ownera@example.test"
OWNER_A_PASSWORD = "owner-a-passphrase"
OWNER_B_EMAIL = "ownerb@example.test"
OWNER_B_PASSWORD = "owner-b-passphrase"

VALID_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode("ascii")
VALID_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 16).decode("ascii")
VALID_WEBP_B64 = base64.b64encode(b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 8).decode("ascii")


class _ActorClient:
    """Isolated cookie jar sharing one TestClient event loop and lifespan."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self._jar = CookieJar()

    def request(self, method: str, url: str, **kwargs: Any):
        previous = self._client.cookies.jar
        self._client.cookies.jar = self._jar
        try:
            return self._client.request(method, url, **kwargs)
        finally:
            self._client.cookies.jar = previous

    def get(self, url: str, **kwargs: Any):
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any):
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any):
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any):
        return self.request("DELETE", url, **kwargs)


class Migration0006AndHelpersTests(IsolatedAsyncioTestCase):
    async def test_migration_0006_upgrade_and_downgrade(self) -> None:
        url = await prepare_test_database(self, "migration_0006.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )

                def _inspect_schema(sync_conn):
                    inspector = inspect(sync_conn)
                    tables = set(inspector.get_table_names())
                    indexes = {idx["name"] for idx in inspector.get_indexes("supplier_sources")}
                    columns = {col["name"] for col in inspector.get_columns("supplier_sources")}
                    return tables, indexes, columns

                tables, indexes, columns = await connection.run_sync(_inspect_schema)
                self.assertIn("supplier_sources", tables)
                self.assertIn("ix_supplier_sources_bot_id", indexes)
                self.assertTrue(
                    {
                        "id",
                        "bot_id",
                        "name",
                        "provider_type",
                        "api_url",
                        "api_key_encrypted",
                        "status",
                        "balance_vnd",
                        "catalog_count",
                        "last_synced_at",
                        "created_at",
                        "updated_at",
                    }.issubset(columns)
                )

            def _downgrade_to_0005(sync_conn):
                alembic = Config(app_config.BACKEND_ROOT / "alembic.ini")
                alembic.attributes["connection"] = sync_conn
                command.downgrade(alembic, "0005_multi_tenant_foundation")

            async with engine.begin() as connection:
                await connection.run_sync(_downgrade_to_0005)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0005_multi_tenant_foundation",
                )
                tables_after = await connection.run_sync(
                    lambda c: set(inspect(c).get_table_names())
                )
                self.assertNotIn("supplier_sources", tables_after)

            await upgrade_database(engine)
            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )

    def test_normalize_completion_templates_and_e2e_verifier(self) -> None:
        self.assertEqual(normalize_completion_templates(None), DEFAULT_COMPLETION_TEMPLATES)
        self.assertEqual(normalize_completion_templates({}), DEFAULT_COMPLETION_TEMPLATES)

        partial = normalize_completion_templates(
            {
                "email": {"vi": "Custom email vi {order_code}", "en": "   "},
                "unknown": {"vi": "ignored"},
            }
        )
        self.assertEqual(partial["email"]["vi"], "Custom email vi {order_code}")
        self.assertEqual(partial["email"]["en"], DEFAULT_COMPLETION_TEMPLATES["email"]["en"])
        self.assertEqual(partial["phone"], DEFAULT_COMPLETION_TEMPLATES["phone"])
        self.assertEqual(partial["custom"], DEFAULT_COMPLETION_TEMPLATES["custom"])
        self.assertNotIn("unknown", partial)

    async def test_e2e_token_verifier_contract(self) -> None:
        identity = await _e2e_token_verifier("987654321:AAH_e2e_valid_token_123456")
        self.assertEqual(identity.telegram_bot_id, 987654321)
        self.assertEqual(identity.username, "e2e_verified_bot")

        with self.assertRaises(HTTPException) as ctx:
            await _e2e_token_verifier("bad-token")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "invalid_bot_token")


class BotConfigApiTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.admin_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    def setUp(self) -> None:
        self.database_url = prepare_sync_test_database(self, "bot_config.db")
        self.encryption_key = generate_encryption_key()
        self.cipher = SecretCipher(self.encryption_key)
        self.verified_tokens: dict[str, TelegramBotIdentity] = {
            "111111:AAH_valid_token_one_12345": TelegramBotIdentity(
                telegram_bot_id=111111, username="merchant_one_bot"
            ),
            "222222:AAH_valid_token_two_12345": TelegramBotIdentity(
                telegram_bot_id=222222, username="merchant_two_bot"
            ),
            "333333:AAH_valid_token_three_1234": TelegramBotIdentity(
                telegram_bot_id=333333, username="merchant_three_bot"
            ),
        }

        async def fake_verifier(token: str) -> TelegramBotIdentity:
            identity = self.verified_tokens.get(token)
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
        self.app = create_app(settings, self.database_url, token_verifier=fake_verifier)
        self._client = self.enterContext(TestClient(self.app, base_url=ORIGIN))
        self.admin_client = _ActorClient(self._client)
        self.owner_a_client = _ActorClient(self._client)
        self.owner_b_client = _ActorClient(self._client)

    def _sign_in(self, client: _ActorClient, email: str, password: str) -> dict:
        resp = client.post(
            "/api/admin/session",
            json={"email": email, "password": password},
            headers=HEADERS,
        )
        self.assertEqual(resp.status_code, 204)
        session = client.get("/api/admin/session")
        self.assertEqual(session.status_code, 200)
        return session.json()

    def _create_tenant_with_owner(
        self, name: str, slug: str, email: str, password: str, max_bots: int = 2
    ) -> dict:
        resp = self.admin_client.post(
            "/api/admin/platform/tenants",
            headers=HEADERS,
            json={
                "name": name,
                "slug": slug,
                "max_bots": max_bots,
                "owner_display_name": name,
                "owner_email": email,
                "owner_password": password,
            },
        )
        self.assertEqual(resp.status_code, 201)
        return resp.json()

    def _create_bot(
        self,
        client: _ActorClient,
        name: str,
        slug: str,
        *,
        bot_token: str | None = None,
    ) -> dict:
        payload: dict[str, Any] = {"name": name, "slug": slug, "status": "draft"}
        if bot_token is not None:
            payload["bot_token"] = bot_token
        resp = client.post("/api/admin/bots", headers=HEADERS, json=payload)
        self.assertEqual(resp.status_code, 201)
        return resp.json()

    def _base_config_payload(self, **overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "owner_telegram_id": 777001,
            "shop_name": "Alpha Digital",
            "tagline": "Fast digital delivery",
            "banner_data_url": None,
            "banner_file_name": None,
            "telegram_support": "@alpha_support",
            "zalo_support": "0909123456",
            "custom_support_message": "Support 24/7",
            "channel_link": "https://t.me/alpha_channel",
            "topic_id": "12",
            "chat_id_or_username": "@alpha_log",
            "markup_percent": 15,
            "base_currency": "VND",
            "sync_source_notifications": False,
            "require_channel_join": True,
            "restock_notifications": True,
            "broadcast_mirroring": True,
            "owner_order_alerts": False,
            "show_api_key_button": False,
            "completion_templates": {
                "email": {"vi": "Email VI {order_code}", "en": "Email EN {order_code}"}
            },
        }
        payload.update(overrides)
        return payload

    def test_get_put_reset_config_token_rotation_and_banner_validation(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)

        # Flagship Bot #1 gets normalized default templates even though migration 0005 seeded {}.
        bot1_cfg = self.admin_client.get("/api/admin/bots/1/config")
        self.assertEqual(bot1_cfg.status_code, 200)
        bot1_data = bot1_cfg.json()
        self.assertEqual(bot1_data["bot_id"], 1)
        self.assertEqual(bot1_data["settings"]["shop_name"], "SUPER MAX STORE")
        self.assertTrue(bot1_data["settings"]["auto_sync_catalog"])
        self.assertEqual(
            bot1_data["settings"]["completion_templates"], DEFAULT_COMPLETION_TEMPLATES
        )
        self.assertEqual(bot1_data["setup"]["is_active"], True)

        # Create Tenant A and a bot without a bot_settings row (simulate missing row in DB).
        self._create_tenant_with_owner("Tenant A", "tenant-a", OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._sign_in(self.owner_a_client, OWNER_A_EMAIL, OWNER_A_PASSWORD)
        bot_a = self._create_bot(
            self.owner_a_client,
            "Alpha Shop",
            "alpha-shop",
            bot_token="111111:AAH_valid_token_one_12345",
        )
        bot_id = bot_a["id"]

        async def delete_bot_settings_row() -> None:
            async with database_engine(self.database_url) as engine:
                async with engine.begin() as conn:
                    await conn.execute(
                        text("DELETE FROM bot_settings WHERE bot_id = :bot_id"),
                        {"bot_id": bot_id},
                    )

        asyncio.run(delete_bot_settings_row())

        synthesized = self.owner_a_client.get(f"/api/admin/bots/{bot_id}/config")
        self.assertEqual(synthesized.status_code, 200)
        self.assertEqual(synthesized.json()["settings"]["shop_name"], "Alpha Shop")
        self.assertTrue(synthesized.json()["settings"]["auto_sync_catalog"])
        self.assertEqual(synthesized.json()["token_masked"], "111111***2345")
        self.assertNotIn("AAH_valid_token_one", synthesized.text)

        # Verify token first so we can verify preservation and reset-on-rotate.
        verify_resp = self.owner_a_client.post(
            f"/api/admin/bots/{bot_id}/verify-token", headers=HEADERS
        )
        self.assertEqual(verify_resp.status_code, 200)

        # Banner validation errors BEFORE DB write.
        oversized_png = "data:image/png;base64," + base64.b64encode(
            b"\x89PNG\r\n\x1a\n" + b"a" * 512_001
        ).decode("ascii")
        too_large_resp = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(
                banner_data_url=oversized_png, banner_file_name="huge.png"
            ),
        )
        self.assertEqual(too_large_resp.status_code, 400)
        self.assertEqual(too_large_resp.json(), {"detail": "banner_too_large"})

        spoofed_png = "data:image/png;base64," + base64.b64encode(b"NOT_A_PNG_FILE").decode("ascii")
        invalid_magic_resp = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(banner_data_url=spoofed_png),
        )
        self.assertEqual(invalid_magic_resp.status_code, 400)
        self.assertEqual(invalid_magic_resp.json(), {"detail": "invalid_banner_image"})

        bad_scheme_resp = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(banner_data_url="data:image/svg+xml;base64,PHN2Zz4="),
        )
        self.assertEqual(bad_scheme_resp.status_code, 400)
        self.assertEqual(bad_scheme_resp.json(), {"detail": "invalid_banner_image"})

        # Valid JPEG/WebP/PNG banner save without touching verified token.
        for fmt, b64 in (
            ("jpeg", VALID_JPEG_B64),
            ("webp", VALID_WEBP_B64),
            ("png", VALID_PNG_B64),
        ):
            ok_resp = self.owner_a_client.put(
                f"/api/admin/bots/{bot_id}/config",
                headers=HEADERS,
                json=self._base_config_payload(
                    banner_data_url=f"data:image/{fmt};base64,{b64}",
                    banner_file_name=f"banner.{fmt}",
                ),
            )
            self.assertEqual(ok_resp.status_code, 200)
            body = ok_resp.json()
            self.assertEqual(body["settings"]["banner_file_name"], f"banner.{fmt}")
            self.assertTrue(body["is_verified"])
            self.assertEqual(body["telegram_bot_id"], 111111)

        # Clearing banner_data_url forces banner_file_name = None.
        cleared_banner = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(
                banner_data_url=None,
                banner_file_name="orphan.png",
            ),
        )
        self.assertEqual(cleared_banner.status_code, 200)
        self.assertIsNone(cleared_banner.json()["settings"]["banner_data_url"])
        self.assertIsNone(cleared_banner.json()["settings"]["banner_file_name"])

        # Zalo support validation: empty allowed, 10 ASCII digits allowed, invalid values -> 400.
        for bad_zalo in ("090912345", "09091234567", "0909abc456", "+84909123456"):
            bad_zalo_resp = self.owner_a_client.put(
                f"/api/admin/bots/{bot_id}/config",
                headers=HEADERS,
                json=self._base_config_payload(zalo_support=bad_zalo),
            )
            self.assertEqual(bad_zalo_resp.status_code, 400)
            self.assertEqual(bad_zalo_resp.json(), {"detail": "invalid_zalo_support"})

        valid_zalo_resp = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(zalo_support=" 0909123456 "),
        )
        self.assertEqual(valid_zalo_resp.status_code, 200)
        self.assertEqual(valid_zalo_resp.json()["settings"]["zalo_support"], "0909123456")

        # Empty shop_name in existing row stays "" (not replaced by bot.name).
        # Also verify auto_sync_catalog=False persists via PUT.
        empty_shop = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(shop_name="", auto_sync_catalog=False),
        )
        self.assertEqual(empty_shop.status_code, 200)
        self.assertEqual(empty_shop.json()["settings"]["shop_name"], "")
        self.assertFalse(empty_shop.json()["settings"]["auto_sync_catalog"])

        # Rotating token clears verification and encrypts new token.
        rotated = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(bot_token="222222:AAH_valid_token_two_12345"),
        )
        self.assertEqual(rotated.status_code, 200)
        rotated_json = rotated.json()
        self.assertTrue(rotated_json["has_token"])
        self.assertEqual(rotated_json["token_masked"], "222222***2345")
        self.assertFalse(rotated_json["is_verified"])
        self.assertIsNone(rotated_json["telegram_bot_id"])
        self.assertIsNone(rotated_json["telegram_username"])
        self.assertNotIn("AAH_valid_token_two", rotated.text)

        # Add a supplier source and verify reset preserves token, owner_telegram_id, and sources.
        source_resp = self.owner_a_client.post(
            f"/api/admin/bots/{bot_id}/sources",
            headers=HEADERS,
            json={
                "name": "CanBoSo Main",
                "provider_type": "canboso_v2",
                "api_url": "https://supplier.example.test/api",
                "api_key": "cbs_live_secret_key_9988",
            },
        )
        self.assertEqual(source_resp.status_code, 201)

        reset_resp = self.owner_a_client.post(
            f"/api/admin/bots/{bot_id}/config/reset", headers=HEADERS
        )
        self.assertEqual(reset_resp.status_code, 200)
        reset_json = reset_resp.json()
        self.assertTrue(reset_json["has_token"])
        self.assertEqual(reset_json["token_masked"], "222222***2345")
        self.assertEqual(reset_json["owner_telegram_id"], 777001)
        self.assertEqual(len(reset_json["sources"]), 1)
        self.assertEqual(reset_json["settings"]["shop_name"], "Alpha Shop")
        self.assertEqual(reset_json["settings"]["tagline"], "")
        self.assertIsNone(reset_json["settings"]["markup_percent"])
        self.assertEqual(reset_json["settings"]["base_currency"], "locale_default")
        self.assertTrue(reset_json["settings"]["sync_source_notifications"])
        self.assertTrue(reset_json["settings"]["auto_sync_catalog"])
        self.assertFalse(reset_json["settings"]["require_channel_join"])
        self.assertEqual(
            reset_json["settings"]["completion_templates"], DEFAULT_COMPLETION_TEMPLATES
        )

        # clear_token=True wipes token & verification.
        cleared_token = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(clear_token=True),
        )
        self.assertEqual(cleared_token.status_code, 200)
        self.assertFalse(cleared_token.json()["has_token"])
        self.assertIsNone(cleared_token.json()["token_masked"])
        self.assertFalse(cleared_token.json()["is_verified"])

    def test_category_grid_settings_default_and_put_round_trip(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        self._create_tenant_with_owner("Tenant A", "tenant-a", OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._sign_in(self.owner_a_client, OWNER_A_EMAIL, OWNER_A_PASSWORD)
        bot = self._create_bot(self.owner_a_client, "Alpha Shop", "alpha-shop")

        config_path = f"/api/admin/bots/{bot['id']}/config"
        initial = self.owner_a_client.get(config_path)
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json()["settings"]["catalog_category_rows"], 4)
        self.assertEqual(initial.json()["settings"]["catalog_category_columns"], 2)
        self.assertEqual(initial.json()["settings"]["category_colors"]["in_stock"], "success")
        colors = dict(enabled=False, in_stock="primary", out_of_stock="default", empty="danger")
        response = self.owner_a_client.put(
            config_path, headers=HEADERS, json=self._base_config_payload(category_colors=colors)
        )
        self.assertEqual(response.json()["settings"]["category_colors"], colors)

        saved = self.owner_a_client.put(
            config_path,
            headers=HEADERS,
            json=self._base_config_payload(catalog_category_rows=5, catalog_category_columns=3),
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["settings"]["catalog_category_rows"], 5)
        self.assertEqual(saved.json()["settings"]["catalog_category_columns"], 3)

        reread = self.owner_a_client.get(config_path)
        self.assertEqual(reread.json()["settings"]["catalog_category_rows"], 5)
        self.assertEqual(reread.json()["settings"]["catalog_category_columns"], 3)
        self.assertEqual(reread.json()["settings"]["category_colors"], colors)

    def test_category_grid_settings_reject_invalid_dimensions(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        config_path = "/api/admin/bots/1/config"
        invalid_dimensions = (
            {"category_colors": {"in_stock": "purple"}},
            {"catalog_category_rows": 0, "catalog_category_columns": 2},
            {"catalog_category_rows": 101, "catalog_category_columns": 1},
            {"catalog_category_rows": 1, "catalog_category_columns": 0},
            {"catalog_category_rows": 1, "catalog_category_columns": 11},
            {"catalog_category_rows": 34, "catalog_category_columns": 3},
        )

        for dimensions in invalid_dimensions:
            with self.subTest(dimensions=dimensions):
                response = self.admin_client.put(
                    config_path,
                    headers=HEADERS,
                    json=self._base_config_payload(**dimensions),
                )
                self.assertEqual(response.status_code, 422)

    def test_category_grid_settings_remain_scoped_to_bot(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        self._create_tenant_with_owner("Tenant A", "tenant-a", OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._create_tenant_with_owner("Tenant B", "tenant-b", OWNER_B_EMAIL, OWNER_B_PASSWORD)
        self._sign_in(self.owner_a_client, OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._sign_in(self.owner_b_client, OWNER_B_EMAIL, OWNER_B_PASSWORD)
        bot_a = self._create_bot(self.owner_a_client, "Alpha Shop", "alpha-shop")
        bot_b = self._create_bot(self.owner_b_client, "Beta Shop", "beta-shop")

        updated_a = self.owner_a_client.put(
            f"/api/admin/bots/{bot_a['id']}/config",
            headers=HEADERS,
            json=self._base_config_payload(
                catalog_category_rows=5,
                catalog_category_columns=3,
                category_colors={"enabled": False, "in_stock": "primary"},
            ),
        )
        self.assertEqual(updated_a.status_code, 200)
        self.assertFalse(updated_a.json()["settings"]["category_colors"]["enabled"])

        config_b = self.owner_b_client.get(f"/api/admin/bots/{bot_b['id']}/config")
        self.assertEqual(config_b.status_code, 200)
        self.assertEqual(config_b.json()["settings"]["catalog_category_rows"], 4)
        self.assertEqual(config_b.json()["settings"]["catalog_category_columns"], 2)
        self.assertTrue(config_b.json()["settings"]["category_colors"]["enabled"])
        self.assertEqual(config_b.json()["settings"]["category_colors"]["in_stock"], "success")

    def test_supplier_sources_encryption_crud_and_cross_tenant_bot_isolation(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        self._create_tenant_with_owner("Tenant A", "tenant-a", OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._create_tenant_with_owner("Tenant B", "tenant-b", OWNER_B_EMAIL, OWNER_B_PASSWORD)

        self._sign_in(self.owner_a_client, OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._sign_in(self.owner_b_client, OWNER_B_EMAIL, OWNER_B_PASSWORD)

        bot_a1 = self._create_bot(self.owner_a_client, "A1", "a1")
        bot_a2 = self._create_bot(self.owner_a_client, "A2", "a2")
        bot_b1 = self._create_bot(self.owner_b_client, "B1", "b1")

        # Invalid URLs rejected with 400 invalid_source_url.
        for bad_url in ("ftp://example.com", "not-a-url", "https://", "https://" + "a" * 500):
            bad_resp = self.owner_a_client.post(
                f"/api/admin/bots/{bot_a1['id']}/sources",
                headers=HEADERS,
                json={
                    "name": "Bad Source",
                    "api_url": bad_url,
                    "api_key": "secret_key_12345",
                },
            )
            self.assertEqual(bad_resp.status_code, 400)
            self.assertEqual(bad_resp.json(), {"detail": "invalid_source_url"})

        raw_key_1 = "cbs_secret_api_key_1234"
        created = self.owner_a_client.post(
            f"/api/admin/bots/{bot_a1['id']}/sources",
            headers=HEADERS,
            json={
                "name": "CanBoSo A1",
                "provider_type": "canboso_v2",
                "api_url": "https://api.supplier.test/v2",
                "api_key": raw_key_1,
            },
        )
        self.assertEqual(created.status_code, 201)
        created_json = created.json()
        source_id = created_json["id"]
        self.assertEqual(created_json["bot_id"], bot_a1["id"])
        self.assertEqual(created_json["api_key_masked"], "cbs_se***1234")
        self.assertNotIn(raw_key_1, created.text)

        async def read_encrypted_key(sid: int) -> str:
            async with database_engine(self.database_url) as engine:
                async with engine.connect() as conn:
                    return await conn.scalar(
                        text("SELECT api_key_encrypted FROM supplier_sources WHERE id = :id"),
                        {"id": sid},
                    )

        encrypted_in_db = asyncio.run(read_encrypted_key(source_id))
        self.assertNotEqual(encrypted_in_db, raw_key_1)
        self.assertEqual(self.cipher.decrypt(encrypted_in_db), raw_key_1)

        # Updating without api_key preserves existing encrypted key.
        updated_keep_key = self.owner_a_client.put(
            f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
            headers=HEADERS,
            json={
                "name": "CanBoSo A1 Updated",
                "provider_type": "canboso_v2",
                "api_url": "https://api.supplier.test/v3",
                "status": "paused",
            },
        )
        self.assertEqual(updated_keep_key.status_code, 200)
        self.assertEqual(updated_keep_key.json()["name"], "CanBoSo A1 Updated")
        self.assertEqual(updated_keep_key.json()["status"], "paused")
        self.assertEqual(updated_keep_key.json()["api_key_masked"], "cbs_se***1234")
        self.assertEqual(self.cipher.decrypt(asyncio.run(read_encrypted_key(source_id))), raw_key_1)

        # Updating with new api_key rotates encryption.
        raw_key_2 = "cbs_rotated_key_9999"
        updated_new_key = self.owner_a_client.put(
            f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
            headers=HEADERS,
            json={
                "name": "CanBoSo A1 Rotated",
                "provider_type": "canboso_v2",
                "api_url": "https://api.supplier.test/v3",
                "api_key": raw_key_2,
                "status": "connected",
            },
        )
        self.assertEqual(updated_new_key.status_code, 200)
        self.assertEqual(updated_new_key.json()["api_key_masked"], "cbs_ro***9999")
        self.assertNotIn(raw_key_2, updated_new_key.text)
        self.assertEqual(self.cipher.decrypt(asyncio.run(read_encrypted_key(source_id))), raw_key_2)

        # Cross-bot isolation within same tenant (A2 cannot modify/delete A1's source).
        self.assertEqual(
            self.owner_a_client.put(
                f"/api/admin/bots/{bot_a2['id']}/sources/{source_id}",
                headers=HEADERS,
                json={
                    "name": "Hijack",
                    "api_url": "https://evil.example/v2",
                    "status": "connected",
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_a_client.delete(
                f"/api/admin/bots/{bot_a2['id']}/sources/{source_id}",
                headers=HEADERS,
            ).status_code,
            404,
        )

        # Cross-tenant isolation (Owner B gets 404 on every Bot A1 config/source/activate route).
        self.assertEqual(
            self.owner_b_client.get(f"/api/admin/bots/{bot_a1['id']}/config").status_code, 404
        )
        self.assertEqual(
            self.owner_b_client.put(
                f"/api/admin/bots/{bot_a1['id']}/config",
                headers=HEADERS,
                json=self._base_config_payload(),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.post(
                f"/api/admin/bots/{bot_a1['id']}/config/reset", headers=HEADERS
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.post(
                f"/api/admin/bots/{bot_a1['id']}/sources",
                headers=HEADERS,
                json={
                    "name": "Hijack",
                    "api_url": "https://evil.example/v2",
                    "api_key": "secret_12345",
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.put(
                f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
                headers=HEADERS,
                json={
                    "name": "Hijack",
                    "api_url": "https://evil.example/v2",
                    "status": "connected",
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.delete(
                f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
                headers=HEADERS,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.post(
                f"/api/admin/bots/{bot_a1['id']}/activate", headers=HEADERS
            ).status_code,
            404,
        )
        # Bot B1 cannot touch Bot A1's source either.
        self.assertEqual(
            self.owner_b_client.delete(
                f"/api/admin/bots/{bot_b1['id']}/sources/{source_id}",
                headers=HEADERS,
            ).status_code,
            404,
        )

        # Owner A deletes source cleanly; second delete returns 404.
        self.assertEqual(
            self.owner_a_client.delete(
                f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
                headers=HEADERS,
            ).status_code,
            204,
        )
        self.assertEqual(
            self.owner_a_client.delete(
                f"/api/admin/bots/{bot_a1['id']}/sources/{source_id}",
                headers=HEADERS,
            ).status_code,
            404,
        )

    def test_setup_progress_and_activation_lifecycle(self) -> None:
        self._sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        self._create_tenant_with_owner("Tenant A", "tenant-a", OWNER_A_EMAIL, OWNER_A_PASSWORD)
        self._sign_in(self.owner_a_client, OWNER_A_EMAIL, OWNER_A_PASSWORD)

        bot = self._create_bot(self.owner_a_client, "Setup Shop", "setup-shop")
        bot_id = bot["id"]

        # 1. Fresh draft bot: 0/5 steps, 0/3 required, cannot activate.
        sess0 = self.owner_a_client.get("/api/admin/session").json()
        self.assertEqual(sess0["bots"][0]["setup_completed_steps"], 0)
        self.assertEqual(sess0["bots"][0]["setup_total_steps"], 5)

        cfg0 = self.owner_a_client.get(f"/api/admin/bots/{bot_id}/config").json()
        self.assertEqual(cfg0["setup"]["completed_steps"], 0)
        self.assertEqual(cfg0["setup"]["total_steps"], 5)
        self.assertEqual(cfg0["setup"]["required_completed"], 0)
        self.assertEqual(cfg0["setup"]["required_total"], 3)
        self.assertFalse(cfg0["setup"]["can_activate"])
        self.assertFalse(cfg0["setup"]["is_active"])

        act0 = self.owner_a_client.post(f"/api/admin/bots/{bot_id}/activate", headers=HEADERS)
        self.assertEqual(act0.status_code, 409)
        self.assertEqual(act0.json(), {"detail": "setup_incomplete"})

        # 2. Add and verify bot token -> bot_token complete, branding still incomplete.
        self.assertEqual(
            self.owner_a_client.post(
                f"/api/admin/bots/{bot_id}/verify-token",
                headers=HEADERS,
                json={"bot_token": "333333:AAH_valid_token_three_1234"},
            ).status_code,
            200,
        )
        sess1 = self.owner_a_client.get("/api/admin/session").json()
        self.assertEqual(sess1["bots"][0]["setup_completed_steps"], 1)
        self.assertEqual(sess1["bots"][0]["setup_total_steps"], 5)
        act1 = self.owner_a_client.post(f"/api/admin/bots/{bot_id}/activate", headers=HEADERS)
        self.assertEqual(act1.status_code, 409)
        self.assertEqual(act1.json(), {"detail": "setup_incomplete"})

        # 3. Complete branding (shop_name + channel_link) and pricing_or_source.
        cfg2 = self.owner_a_client.put(
            f"/api/admin/bots/{bot_id}/config",
            headers=HEADERS,
            json=self._base_config_payload(
                shop_name="Setup Shop",
                telegram_support="",
                channel_link="https://t.me/setup_shop_news",
                markup_percent=20,
            ),
        ).json()
        steps2 = {s["key"]: s["completed"] for s in cfg2["setup"]["steps"]}
        self.assertTrue(steps2["bot_token"])
        self.assertTrue(steps2["shop_branding"])
        self.assertTrue(steps2["pricing_or_source"])
        self.assertFalse(steps2["catalog"])
        self.assertFalse(steps2["activate"])
        self.assertTrue(cfg2["setup"]["can_activate"])
        self.assertEqual(cfg2["setup"]["required_completed"], 2)
        sess2 = self.owner_a_client.get("/api/admin/session").json()
        self.assertEqual(sess2["bots"][0]["setup_completed_steps"], 3)
        self.assertEqual(sess2["bots"][0]["setup_total_steps"], 5)

        # 4. Add hidden category & product -> catalog step still False until both are visible.
        cat_resp = self.owner_a_client.post(
            "/api/admin/categories",
            headers={**HEADERS, "X-Bot-Id": str(bot_id)},
            json={"name_vi": "Gói AI", "name_en": "AI Plans", "sort_order": 0},
        )
        self.assertEqual(cat_resp.status_code, 201)
        cat_id = cat_resp.json()["id"]

        prod_resp = self.owner_a_client.post(
            "/api/admin/products",
            headers={**HEADERS, "X-Bot-Id": str(bot_id)},
            json={
                "category_id": cat_id,
                "name_vi": "Pro",
                "name_en": "Pro",
                "price_vnd": 100000,
                "sort_order": 0,
            },
        )
        self.assertEqual(prod_resp.status_code, 201)
        prod_id = prod_resp.json()["id"]

        self.assertEqual(
            self.owner_a_client.put(
                f"/api/admin/categories/{cat_id}/visibility",
                headers={**HEADERS, "X-Bot-Id": str(bot_id)},
                json={"is_visible": True},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.owner_a_client.put(
                f"/api/admin/products/{prod_id}/visibility",
                headers={**HEADERS, "X-Bot-Id": str(bot_id)},
                json={"is_visible": True},
            ).status_code,
            200,
        )

        # 5. Activate -> 200 and all 5 steps complete!
        activated = self.owner_a_client.post(f"/api/admin/bots/{bot_id}/activate", headers=HEADERS)
        self.assertEqual(activated.status_code, 200)
        act_json = activated.json()
        self.assertEqual(act_json["status"], "active")
        self.assertTrue(act_json["setup"]["is_active"])
        self.assertEqual(act_json["setup"]["completed_steps"], 5)
        self.assertEqual(act_json["setup"]["required_completed"], 3)
        sess5 = self.owner_a_client.get("/api/admin/session").json()
        self.assertEqual(sess5["bots"][0]["setup_completed_steps"], 5)
        self.assertEqual(sess5["bots"][0]["setup_total_steps"], 5)

        # 6. Concurrent token clear & activation invariant + clear_token rejection.
        async def reset_to_draft_and_race_clear() -> tuple[BotActivateStatus, str]:
            async with database_engine(self.database_url) as engine:
                sessions = async_sessionmaker(engine)
                repo = BotConfigRepository(sessions)
                async with engine.begin() as conn:
                    await conn.execute(
                        text("UPDATE bots SET status = 'draft' WHERE id = :bot_id"),
                        {"bot_id": bot_id},
                    )
                save_result, activate_result = await asyncio.gather(
                    repo.save_bot_config(
                        bot_id,
                        owner_telegram_id=777001,
                        bot_token_encrypted=None,
                        update_token=True,
                        shop_name="Setup Shop",
                        tagline="",
                        banner_data_url=None,
                        banner_file_name=None,
                        telegram_support="@setup",
                        zalo_support="",
                        custom_support_message="",
                        channel_link="",
                        topic_id="",
                        chat_id_or_username="",
                        markup_percent=20,
                        base_currency="locale_default",
                        sync_source_notifications=True,
                        require_channel_join=False,
                        restock_notifications=False,
                        broadcast_mirroring=False,
                        owner_order_alerts=True,
                        show_api_key_button=True,
                        completion_templates=None,
                    ),
                    repo.activate_bot(bot_id),
                )
                assert save_result is not None
                activate_status, _ = activate_result
                snap = await repo.get_bot_config(bot_id)
                assert snap is not None
                return activate_status, snap.bot.status

        race_status, final_bot_status = asyncio.run(reset_to_draft_and_race_clear())
        self.assertIn(
            race_status, {BotActivateStatus.SETUP_INCOMPLETE, BotActivateStatus.ACTIVATED}
        )
        if race_status == BotActivateStatus.SETUP_INCOMPLETE:
            self.assertEqual(final_bot_status, "draft")

        # Clearing token via PUT /config leaves bot unable to activate (409 setup_incomplete).
        self.assertEqual(
            self.owner_a_client.put(
                f"/api/admin/bots/{bot_id}/config",
                headers=HEADERS,
                json=self._base_config_payload(clear_token=True),
            ).status_code,
            200,
        )
        post_clear_activate = self.owner_a_client.post(
            f"/api/admin/bots/{bot_id}/activate", headers=HEADERS
        )
        self.assertEqual(post_clear_activate.status_code, 409)
        self.assertEqual(post_clear_activate.json(), {"detail": "setup_incomplete"})
