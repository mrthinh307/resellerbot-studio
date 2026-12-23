from unittest import TestCase
from unittest.mock import AsyncMock, patch

from db_helpers import prepare_sync_test_database
from e2e_app_factory import _e2e_supplier_adapter_factory
from fastapi.testclient import TestClient
from pwdlib import PasswordHash

from resellerbot_studio.admin_api.app import create_app
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.security import generate_encryption_key

ORIGIN = "http://127.0.0.1:3000"


class MenuApiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "test-menu-password"
        cls.password_hash = PasswordHash.recommended().hash(cls.password)

    def setUp(self):
        self.app = create_app(
            AdminSettings(
                owner_id=42,
                email="admin@example.test",
                password_hash=self.password_hash,
                allowed_origins=(ORIGIN,),
                encryption_key=generate_encryption_key(),
            ),
            prepare_sync_test_database(self),
            supplier_adapter_factory=_e2e_supplier_adapter_factory,
        )
        self.client = self.enterContext(
            TestClient(self.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        )
        self.login("admin@example.test")
        result = self.client.post(
            "/api/admin/platform/tenants",
            json={
                "name": "Tenant",
                "slug": "tenant",
                "max_bots": 2,
                "owner_display_name": "Owner",
                "owner_email": "owner@example.test",
                "owner_password": self.password,
            },
        )
        self.assertEqual(result.status_code, 201)
        self.login("owner@example.test")
        self.bots = [
            self.client.post("/api/admin/bots", json={"name": s, "slug": s}).json()["id"]
            for s in ("one", "two")
        ]
        self.client.headers["X-Bot-Id"] = str(self.bots[0])
        self.path = f"/api/admin/bots/{self.bots[0]}/menu"

    def login(self, email):
        self.client.cookies.clear()
        result = self.client.post(
            "/api/admin/session", json={"email": email, "password": self.password}
        )
        self.assertEqual(result.status_code, 204)

    def menu(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_draft_preview_publish_restore_and_conflicts(self):
        original = self.menu()
        self.assertEqual(original["published_config"]["template_id"], "blank")
        templates = self.client.get(self.path + "/templates").json()
        self.assertEqual(len(templates), 4)
        config = templates[1]
        config["welcome"] = {
            "mode": "custom",
            "vi": "Xin chào {shop_name}",
            "en": "Hi {first_name}",
        }
        payload = {"revision": original["revision"], "config": config}
        preview = self.client.post(self.path + "/preview", json=payload).json()
        self.assertEqual(preview["welcome"]["vi"], "Xin chào one")
        self.assertIsNone(self.menu()["draft_config"])
        response = self.client.put(self.path + "/draft", json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.menu()["published_config"], original["published_config"])
        self.assertEqual(self.client.put(self.path + "/draft", json=payload).status_code, 409)
        version = {"revision": response.json()["revision"]}
        published = self.client.post(self.path + "/publish", json=version).json()
        self.assertEqual(published["published_config"], config)
        self.assertTrue(published["has_previous"])
        self.assertIsNone(published["draft_config"])
        restored = self.client.post(
            self.path + "/restore", json={"revision": published["revision"]}
        ).json()
        self.assertEqual(restored["draft_config"], original["published_config"])
        self.assertEqual(restored["published_config"], config)
        discarded = self.client.request(
            "DELETE", self.path + "/draft", json={"revision": restored["revision"]}
        )
        self.assertIsNone(discarded.json()["draft_config"])
        self.assertEqual(
            self.client.post(
                self.path + "/publish", json={"revision": discarded.json()["revision"]}
            ).status_code,
            409,
        )

    def test_incomplete_draft_and_scope(self):
        state = self.menu()
        config = self.client.get(self.path + "/templates").json()[1]
        button = config["quick_menu"]["rows"][0][0]
        button["label"]["en"] = ""
        payload = {"revision": state["revision"], "config": config}
        draft = self.client.put(self.path + "/draft", json=payload).json()
        self.assertEqual(draft["issues"][0]["code"], "required")
        self.assertEqual(
            self.client.post(
                self.path + "/publish", json={"revision": draft["revision"]}
            ).status_code,
            422,
        )
        payload["revision"] = draft["revision"]
        button["action"] = {"type": "store.category", "category_id": 999999}
        self.assertEqual(self.client.put(self.path + "/draft", json=payload).status_code, 422)
        button["action"] = {"type": "core.url", "url": "http://invalid.test"}
        self.assertEqual(self.client.put(self.path + "/draft", json=payload).status_code, 422)
        self.assertEqual(
            self.client.get(self.path, headers={"X-Bot-Id": str(self.bots[1])}).status_code, 404
        )
        for suffix in ("", "/templates", "/actions"):
            self.assertEqual(
                self.client.get(
                    "/api/admin/bots/1/menu" + suffix, headers={"X-Bot-Id": "1"}
                ).status_code,
                404,
            )
        self.assertEqual(
            self.client.put(
                "/api/admin/bots/1/menu/draft",
                headers={"X-Bot-Id": "1"},
                json={
                    "revision": 0,
                    "config": config | {"quick_menu": {"enabled": False, "rows": []}},
                },
            ).status_code,
            404,
        )

    def test_publish_survives_temporary_telegram_failure(self):
        self.login("admin@example.test")
        self.client.headers["X-Bot-Id"] = "1"
        self.path = "/api/admin/bots/1/menu"
        current = self.menu()
        draft = self.client.put(
            self.path + "/draft",
            json={
                "revision": current["revision"],
                "config": self.client.get(self.path + "/templates").json()[0],
            },
        ).json()
        with patch.object(
            self.app.state.bot_runtime,
            "sync_menu_commands",
            new=AsyncMock(side_effect=TimeoutError),
        ):
            published = self.client.post(
                self.path + "/publish", json={"revision": draft["revision"]}
            )
        self.assertEqual(published.status_code, 200)
        self.assertEqual(self.menu()["published_config"]["template_id"], "blank")
        self.assertIsNone(self.menu()["commands_synced_version"])

    def test_supplier_sync_and_settings_reset_preserve_menu_and_draft(self):
        base = self.path.removesuffix("/menu")
        template = self.client.get(self.path + "/templates").json()[1]
        template["welcome"] = {"mode": "custom", "vi": "Xin chào", "en": "Greetings"}
        draft = self.client.put(
            self.path + "/draft", json={"revision": 0, "config": template}
        ).json()
        published = self.client.post(
            self.path + "/publish", json={"revision": draft["revision"]}
        ).json()
        template["quick_menu"]["rows"][0][0]["label"]["vi"] = "Kho hàng"
        saved = self.client.put(
            self.path + "/draft", json={"revision": published["revision"], "config": template}
        ).json()
        source = self.client.post(
            base + "/sources",
            json={
                "name": "Supplier",
                "provider_type": "canboso_v2",
                "api_url": "https://supplier.example.test",
                "api_key": "fixture",
            },
        ).json()
        synced = self.client.post(f"{base}/sources/{source['id']}/sync")
        self.assertEqual(synced.json()["created"], 2)
        self.assertEqual(self.menu(), saved)
        self.assertEqual(self.client.post(base + "/config/reset").status_code, 200)
        self.assertEqual(self.menu(), saved)
        option = self.client.get("/api/admin/categories/options").json()[0]
        self.client.headers["X-Bot-Id"] = str(self.bots[1])
        template["quick_menu"]["rows"][0][0]["action"] = {
            "type": "store.category",
            "category_id": option["id"],
        }
        other = f"/api/admin/bots/{self.bots[1]}/menu"
        rejected = self.client.put(other + "/draft", json={"revision": 0, "config": template})
        self.assertEqual(rejected.status_code, 422)
        self.assertIsNone(self.client.get(other).json()["draft_config"])
