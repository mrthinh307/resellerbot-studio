import asyncio
from http.cookiejar import CookieJar
from typing import Any
from unittest import TestCase

from db_helpers import prepare_sync_test_database
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import text

from resellerbot_studio.admin_api.app import TelegramBotIdentity, create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.security import generate_encryption_key
from resellerbot_studio.security.secrets import SecretCipher

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
ADMIN_EMAIL = "superadmin@example.test"
ADMIN_PASSWORD = "super-admin-passphrase"
OWNER_B_EMAIL = "ownerb@example.test"
OWNER_B_PASSWORD = "owner-b-passphrase"
OWNER_B_NEW_PASSWORD = "owner-b-new-passphrase"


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


class MultiTenantApiTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.admin_hash = PasswordHash.recommended().hash(ADMIN_PASSWORD)

    def setUp(self) -> None:
        self.database_url = prepare_sync_test_database(self, "multi_tenant.db")
        self.encryption_key = generate_encryption_key()
        self.verifier_hook = None
        self.verified_tokens: dict[str, TelegramBotIdentity] = {
            "111111:AAH_valid_token_one_12345": TelegramBotIdentity(
                telegram_bot_id=111111, username="merchant_one_bot"
            ),
            "222222:AAH_valid_token_two_12345": TelegramBotIdentity(
                telegram_bot_id=222222, username="merchant_two_bot"
            ),
        }

        async def fake_verifier(token: str) -> TelegramBotIdentity:
            if self.verifier_hook is not None:
                return await self.verifier_hook(token)
            identity = self.verified_tokens.get(token)
            if identity is None:
                from fastapi import HTTPException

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
        self.owner_b_client = _ActorClient(self._client)

    def sign_in(self, client: _ActorClient, email: str, password: str) -> dict:
        resp = client.post(
            "/api/admin/session",
            json={"email": email, "password": password},
            headers=HEADERS,
        )
        self.assertEqual(resp.status_code, 204)
        session = client.get("/api/admin/session")
        self.assertEqual(session.status_code, 200)
        return session.json()

    def test_token_verification_does_not_overwrite_a_concurrent_token_change(self) -> None:
        self.sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        submitted_token = "111111:AAH_valid_token_one_12345"
        concurrent_token = "222222:AAH_valid_token_two_12345"
        cipher = SecretCipher(self.encryption_key)

        async def rotate_token_during_verification(token: str) -> TelegramBotIdentity:
            self.assertEqual(token, submitted_token)
            async with database_engine(self.database_url) as engine:
                async with engine.begin() as connection:
                    await connection.execute(
                        text("UPDATE bots SET bot_token_encrypted = :token WHERE id = 1"),
                        {"token": cipher.encrypt(concurrent_token)},
                    )
            return self.verified_tokens[submitted_token]

        self.verifier_hook = rotate_token_during_verification
        response = self.admin_client.post(
            "/api/admin/bots/1/verify-token",
            headers=HEADERS,
            json={"bot_token": submitted_token},
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"detail": "bot_token_changed"})

        async def read_bot() -> tuple[str | None, int | None, str | None]:
            async with database_engine(self.database_url) as engine:
                async with engine.connect() as connection:
                    row = (
                        await connection.execute(
                            text(
                                "SELECT bot_token_encrypted, telegram_bot_id, telegram_username "
                                "FROM bots WHERE id = 1"
                            )
                        )
                    ).one()
                    return row.bot_token_encrypted, row.telegram_bot_id, row.telegram_username

        encrypted, telegram_bot_id, username = asyncio.run(read_bot())
        self.assertEqual(cipher.decrypt(encrypted), concurrent_token)
        self.assertIsNone(telegram_bot_id)
        self.assertIsNone(username)

    def test_updating_a_verified_bot_token_clears_its_identity(self) -> None:
        self.sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        old_token = "111111:AAH_valid_token_one_12345"
        verified = self.admin_client.post(
            "/api/admin/bots/1/verify-token",
            headers=HEADERS,
            json={"bot_token": old_token},
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.json()["telegram_bot_id"], 111111)

        updated = self.admin_client.put(
            "/api/admin/bots/1",
            headers=HEADERS,
            json={
                "name": "Primary Bot",
                "owner_telegram_id": 42,
                "status": "active",
                "bot_token": "222222:AAH_valid_token_two_12345",
            },
        )

        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.json()["has_token"])
        self.assertIsNone(updated.json()["telegram_bot_id"])
        self.assertIsNone(updated.json()["telegram_username"])
        self.assertNotIn(old_token, updated.text)

    def test_multi_tenant_lifecycle_rbac_isolation_and_verification(self) -> None:
        # 1. Super Admin creates Tenant B (max_bots=1) + Owner B
        admin_session = self.sign_in(self.admin_client, ADMIN_EMAIL, ADMIN_PASSWORD)
        self.assertEqual(admin_session["user"]["role"], "super_admin")
        self.assertEqual(admin_session["active_bot_id"], 1)

        # Seed a category in Bot #1 (SUPER MAX STORE)
        bot1_cat = self.admin_client.post(
            "/api/admin/categories",
            headers={**HEADERS, "X-Bot-Id": "1"},
            json={"name_vi": "Bot 1 Cat", "name_en": "Bot 1 Cat", "sort_order": 0},
        )
        self.assertEqual(bot1_cat.status_code, 201)
        bot1_cat_id = bot1_cat.json()["id"]

        created_tenant = self.admin_client.post(
            "/api/admin/platform/tenants",
            headers=HEADERS,
            json={
                "name": "Merchant B",
                "slug": "merchant-b",
                "max_bots": 1,
                "owner_display_name": "Owner B",
                "owner_email": OWNER_B_EMAIL,
                "owner_password": OWNER_B_PASSWORD,
            },
        )
        self.assertEqual(created_tenant.status_code, 201)
        tenant_b = created_tenant.json()
        self.assertEqual(tenant_b["max_bots"], 1)
        self.assertEqual(tenant_b["users"][0]["email"], OWNER_B_EMAIL)

        # 2. Owner B signs in; cannot access platform endpoints (403); has 0 bots initially
        owner_session = self.sign_in(self.owner_b_client, OWNER_B_EMAIL, OWNER_B_PASSWORD)
        self.assertEqual(owner_session["user"]["role"], "tenant_owner")
        self.assertIsNone(owner_session["active_bot_id"])
        self.assertEqual(owner_session["bots"], [])
        self.assertEqual(self.owner_b_client.get("/api/admin/platform/tenants").status_code, 403)
        self.assertEqual(self.owner_b_client.get("/api/admin/categories").status_code, 400)

        # 3. Owner B creates Bot B1 (201); second bot hits quota_exceeded (409)
        bot_b1_resp = self.owner_b_client.post(
            "/api/admin/bots",
            headers=HEADERS,
            json={
                "name": "Merchant B Shop",
                "slug": "merchant-b-shop",
                "bot_token": "111111:AAH_valid_token_one_12345",
                "status": "draft",
            },
        )
        self.assertEqual(bot_b1_resp.status_code, 201)
        bot_b1 = bot_b1_resp.json()
        self.assertTrue(bot_b1["has_token"])
        self.assertEqual(bot_b1["token_masked"], "111111***2345")
        self.assertNotIn("AAH_valid_token_one", bot_b1_resp.text)

        quota_hit = self.owner_b_client.post(
            "/api/admin/bots",
            headers=HEADERS,
            json={"name": "Extra Bot", "slug": "extra-bot"},
        )
        self.assertEqual(quota_hit.status_code, 409)
        self.assertEqual(quota_hit.json()["detail"], "quota_exceeded")

        # Raise max_bots to 2 and create Bot B2
        updated_tenant = self.admin_client.put(
            f"/api/admin/platform/tenants/{tenant_b['id']}",
            headers=HEADERS,
            json={"name": "Merchant B", "max_bots": 2, "status": "active"},
        )
        self.assertEqual(updated_tenant.status_code, 200)

        bot_b2_resp = self.owner_b_client.post(
            "/api/admin/bots",
            headers=HEADERS,
            json={"name": "Merchant B Backup", "slug": "merchant-b-backup"},
        )
        self.assertEqual(bot_b2_resp.status_code, 201)
        bot_b2 = bot_b2_resp.json()

        # 4. Verify Bot B1 token via injected verifier & check duplicate Telegram bot protection
        verify_b1 = self.owner_b_client.post(
            f"/api/admin/bots/{bot_b1['id']}/verify-token", headers=HEADERS
        )
        self.assertEqual(verify_b1.status_code, 200)
        self.assertEqual(verify_b1.json()["telegram_bot_id"], 111111)
        self.assertEqual(verify_b1.json()["telegram_username"], "merchant_one_bot")

        duplicate_verify = self.owner_b_client.post(
            f"/api/admin/bots/{bot_b2['id']}/verify-token",
            headers=HEADERS,
            json={"bot_token": "111111:AAH_valid_token_one_12345"},
        )
        self.assertEqual(duplicate_verify.status_code, 409)
        self.assertEqual(duplicate_verify.json()["detail"], "telegram_bot_already_connected")

        # 5. Cross-bot & cross-tenant catalog isolation
        b1_cat = self.owner_b_client.post(
            "/api/admin/categories",
            headers={**HEADERS, "X-Bot-Id": str(bot_b1["id"])},
            json={"name_vi": "B1 Cat", "name_en": "B1 Cat", "sort_order": 0},
        )
        self.assertEqual(b1_cat.status_code, 201)

        # Switching active bot to B2 sees empty categories
        self.assertEqual(
            self.owner_b_client.put(
                "/api/admin/session/active-bot",
                headers=HEADERS,
                json={"bot_id": bot_b2["id"]},
            ).status_code,
            204,
        )
        self.assertEqual(self.owner_b_client.get("/api/admin/categories").json()["items"], [])

        # Owner B cannot access Bot #1 via X-Bot-Id or /bots/1 or delete Bot #1
        self.assertEqual(
            self.owner_b_client.get("/api/admin/categories", headers={"X-Bot-Id": "1"}).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.put(
                f"/api/admin/categories/{bot1_cat_id}",
                headers=HEADERS,
                json={"name_vi": "Hijack", "name_en": "Hijack", "sort_order": 0},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.owner_b_client.delete("/api/admin/bots/1", headers=HEADERS).status_code, 404
        )
        self.assertEqual(
            self.admin_client.delete("/api/admin/bots/1", headers=HEADERS).status_code, 409
        )

        # Deleting Bot B2 succeeds
        self.assertEqual(
            self.owner_b_client.delete(
                f"/api/admin/bots/{bot_b2['id']}", headers=HEADERS
            ).status_code,
            204,
        )

        # 6. Owner B changes own password; other session revoked
        other_b_client = _ActorClient(self._client)
        self.sign_in(other_b_client, OWNER_B_EMAIL, OWNER_B_PASSWORD)

        self.assertEqual(
            self.owner_b_client.put(
                "/api/admin/session/password",
                headers=HEADERS,
                json={"current_password": "wrong-password", "new_password": OWNER_B_NEW_PASSWORD},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.owner_b_client.put(
                "/api/admin/session/password",
                headers=HEADERS,
                json={"current_password": OWNER_B_PASSWORD, "new_password": OWNER_B_NEW_PASSWORD},
            ).status_code,
            204,
        )
        self.assertEqual(other_b_client.get("/api/admin/session").status_code, 401)
        self.assertEqual(self.owner_b_client.get("/api/admin/session").status_code, 200)

        # 7. Suspending Tenant B revokes active session and blocks re-login
        self.assertEqual(
            self.admin_client.put(
                f"/api/admin/platform/tenants/{tenant_b['id']}",
                headers=HEADERS,
                json={"name": "Merchant B", "max_bots": 2, "status": "suspended"},
            ).status_code,
            200,
        )
        self.assertEqual(self.owner_b_client.get("/api/admin/session").status_code, 401)
        blocked_login = self.owner_b_client.post(
            "/api/admin/session",
            json={"email": OWNER_B_EMAIL, "password": OWNER_B_NEW_PASSWORD},
            headers=HEADERS,
        )
        self.assertEqual(blocked_login.status_code, 403)
        self.assertEqual(blocked_login.json()["detail"], "account_disabled")
