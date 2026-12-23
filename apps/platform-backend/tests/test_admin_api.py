import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase

from db_helpers import prepare_sync_test_database, prepare_test_database
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.admin_api.app import create_app
from resellerbot_studio.admin_api.auth import (
    _MAX_PASSWORD_VERIFICATIONS,
    COOKIE_NAME,
)
from resellerbot_studio.admin_api.settings import AdminSettings
from resellerbot_studio.catalog_admin import (
    ProductChange,
    ProductOperation,
    product_description,
    product_name,
    product_price_vnd,
    product_sort_order,
)
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.platform import BotCreateStatus, PlatformRepository, TenantCreateStatus

ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"Origin": ORIGIN}
SESSION = "/api/admin/session"
CATEGORIES = "/api/admin/categories"
PRODUCTS = "/api/admin/products"
LOGIN = {"email": "owner@example.test", "password": "test owner passphrase"}


class SharedDatabaseStartupTests(IsolatedAsyncioTestCase):
    async def test_bot_and_admin_api_can_start_migrations_together(self) -> None:
        url = await prepare_test_database(self, "shared.db")
        async with database_engine(url) as bot, database_engine(url) as api:
            results = await asyncio.gather(
                upgrade_database(bot), upgrade_database(api), return_exceptions=True
            )
            self.assertEqual(results, [None, None])
            async with api.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )


class BotQuotaConcurrencyTests(IsolatedAsyncioTestCase):
    async def test_concurrent_creates_cannot_exceed_tenant_bot_quota(self) -> None:
        url = await prepare_test_database(self, "bot_quota.db")
        async with database_engine(url) as engine:
            await upgrade_database(engine)
            platform = PlatformRepository(async_sessionmaker(engine))
            status, tenant = await platform.create_tenant_with_owner(
                name="Quota Tenant",
                slug="quota-tenant",
                max_bots=1,
                owner_email="quota-owner@example.test",
                owner_password_hash="test-hash",
                owner_display_name="Quota Owner",
            )
            self.assertEqual(status, TenantCreateStatus.CREATED)
            assert tenant is not None

            async def create_bot(slug: str):
                return await platform.create_bot(
                    tenant.tenant.id,
                    name=slug,
                    slug=slug,
                    bot_token_encrypted=None,
                    owner_telegram_id=None,
                    status="draft",
                    webhook_secret=f"secret-{slug}",
                )

            results = await asyncio.gather(create_bot("first-bot"), create_bot("second-bot"))
            self.assertCountEqual(
                [result[0] for result in results],
                [BotCreateStatus.CREATED, BotCreateStatus.QUOTA_EXCEEDED],
            )


class AdminApiTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.password_hash = PasswordHash.recommended().hash(LOGIN["password"])

    def setUp(self) -> None:
        self.database_url = prepare_sync_test_database(self, "catalog.db")
        settings = AdminSettings(42, LOGIN["email"], self.password_hash, (ORIGIN,))
        self.app = create_app(settings, self.database_url)
        self.client = self.enterContext(TestClient(self.app, base_url=ORIGIN))

    def _db_scalar(self, sql: str, params: dict | None = None):
        async def run():
            async with database_engine(self.database_url) as engine:
                async with engine.connect() as connection:
                    return await connection.scalar(text(sql), params or {})

        return asyncio.run(run())

    def _db_rows(self, sql: str, params: dict | None = None) -> list[tuple]:
        async def run():
            async with database_engine(self.database_url) as engine:
                async with engine.connect() as connection:
                    result = await connection.execute(text(sql), params or {})
                    return [tuple(row) for row in result]

        return asyncio.run(run())

    def _db_execute(self, sql: str, params: dict | None = None) -> None:
        async def run():
            async with database_engine(self.database_url) as engine:
                async with engine.begin() as connection:
                    await connection.execute(text(sql), params or {})

        asyncio.run(run())

    def login(self) -> None:
        response = self.client.post(SESSION, json=LOGIN, headers=HEADERS)
        self.assertEqual(response.status_code, 204)
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        session = self.client.get(SESSION)
        self.assertEqual(session.status_code, 200)
        payload = session.json()
        self.assertEqual(payload["user"]["email"], LOGIN["email"])
        self.assertEqual(payload["user"]["role"], "super_admin")
        self.assertEqual(payload["active_bot_id"], 1)

    def test_requires_a_session_and_same_origin_for_writes(self) -> None:
        self.assertEqual(self.client.get(CATEGORIES).status_code, 401)
        self.assertEqual(self.client.post(SESSION, json=LOGIN).status_code, 403)
        self.login()
        foreign = {"Origin": "https://other.example.test"}
        self.assertEqual(self.client.post(CATEGORIES, headers=foreign, json={}).status_code, 403)
        self.assertEqual(self.client.get(CATEGORIES).json()["items"], [])

    def test_rejects_wrong_password_and_unknown_email(self) -> None:
        for changes in ({"password": "wrong password"}, {"email": "another@example.test"}):
            with self.subTest(changes=changes):
                response = self.client.post(SESSION, json={**LOGIN, **changes}, headers=HEADERS)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {"detail": "invalid_credentials"})
                self.assertNotIn(COOKIE_NAME, self.client.cookies)
                self.assertEqual(self.client.get(CATEGORIES).status_code, 401)

    def test_invalid_request_does_not_echo_credentials(self) -> None:
        invalid = self.client.post(SESSION, json={**LOGIN, "email": []}, headers=HEADERS)
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn(LOGIN["password"], invalid.text)

    def test_limits_repeated_failed_attempts(self) -> None:
        for _ in range(5):
            response = self.client.post(
                SESSION, json={**LOGIN, "password": "wrong"}, headers=HEADERS
            )
            self.assertEqual(response.status_code, 401)
        response = self.client.post(SESSION, json=LOGIN, headers=HEADERS)
        self.assertEqual(response.status_code, 429)
        self.assertIn("retry-after", response.headers)
        self.assertNotIn(COOKIE_NAME, self.client.cookies)
        other_account = self.client.post(
            SESSION,
            json={"email": "another@example.test", "password": "wrong"},
            headers=HEADERS,
        )
        self.assertEqual(other_account.status_code, 401)

    def test_rejects_login_when_password_hash_capacity_is_full(self) -> None:
        slots = self.app.state.admin_auth._password_verifications

        async def fill_slots() -> None:
            for _ in range(_MAX_PASSWORD_VERIFICATIONS):
                await slots.acquire()

        asyncio.run(fill_slots())
        try:
            responses = [self.client.post(SESSION, json=LOGIN, headers=HEADERS) for _ in range(5)]
        finally:
            for _ in range(_MAX_PASSWORD_VERIFICATIONS):
                slots.release()

        self.assertTrue(all(response.status_code == 429 for response in responses))
        self.login()

    def test_catalog_edits_reach_the_customer_database_and_are_audited(self) -> None:
        self.login()
        original = {"name_vi": " Tài nguyên ", "name_en": "Design resources", "sort_order": 5}
        result = self.client.post(CATEGORIES, headers=HEADERS, json=original)
        self.assertEqual(result.status_code, 201)
        category = result.json()
        self.assertEqual(category["name_vi"], "Tài nguyên")
        self.assertEqual(category["sort_order"], 5)
        self.assertFalse(category["is_visible"])
        self.assertEqual(category["product_count"], 0)
        path = f"{CATEGORIES}/{category['id']}"

        edit = {"name_vi": "Thiết kế", "name_en": "Design", "sort_order": 1}
        response = self.client.put(path, headers=HEADERS, json=edit)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name_vi"], "Thiết kế")
        self.assertEqual(response.json()["sort_order"], 1)
        self.assertEqual(self.client.put(path, headers=HEADERS, json=edit).status_code, 200)
        self.assertEqual(
            self.client.put(path, headers=HEADERS, json={**edit, "sort_order": -1}).status_code, 422
        )
        self.assertTrue(
            self.client.put(
                f"{path}/visibility", headers=HEADERS, json={"is_visible": True}
            ).json()["is_visible"]
        )
        self.assertEqual(
            self._db_scalar("SELECT name_vi FROM catalog_categories WHERE is_visible"),
            "Thiết kế",
        )
        self.assertFalse(
            self.client.put(
                f"{path}/visibility", headers=HEADERS, json={"is_visible": False}
            ).json()["is_visible"]
        )
        self.assertIsNone(
            self._db_scalar("SELECT name_vi FROM catalog_categories WHERE is_visible")
        )
        audit = self._db_rows(
            "SELECT actor_telegram_id, action FROM catalog_admin_audit ORDER BY id"
        )
        self.assertEqual(audit, [(42, "create"), (42, "edit"), (42, "publish"), (42, "hide")])

    def test_category_pagination_counts_only_the_selected_status(self) -> None:
        self.login()
        category_ids = {}
        for name, order, is_visible in (
            ("Docs", 30, True),
            ("Design", 10, False),
            ("Tools", 20, True),
        ):
            created = self.client.post(
                CATEGORIES,
                headers=HEADERS,
                json={"name_vi": name, "name_en": name, "sort_order": order},
            )
            self.assertEqual(created.status_code, 201)
            category_ids[name] = created.json()["id"]
            if is_visible:
                response = self.client.put(
                    f"{CATEGORIES}/{category_ids[name]}/visibility",
                    headers=HEADERS,
                    json={"is_visible": True},
                )
                self.assertEqual(response.status_code, 200)

        all_page = self.client.get(CATEGORIES, params={"status": "all"}).json()
        self.assertEqual([row["name_en"] for row in all_page["items"]], ["Design", "Tools", "Docs"])
        self.assertEqual(all_page["total"], 3)
        self.assertEqual(self.client.get(CATEGORIES, params={"status": "unknown"}).status_code, 422)

        first_page = self.client.get(CATEGORIES, params={"status": "published", "limit": 1}).json()
        self.assertEqual([row["name_en"] for row in first_page["items"]], ["Tools"])
        self.assertEqual(first_page["total"], 2)
        self.assertTrue(first_page["has_more"])

        last_page = self.client.get(
            CATEGORIES, params={"status": "published", "limit": 1, "offset": 1}
        ).json()
        self.assertEqual([row["name_en"] for row in last_page["items"]], ["Docs"])
        self.assertEqual(last_page["total"], 2)
        self.assertFalse(last_page["has_more"])

        hidden = self.client.put(
            f"{CATEGORIES}/{category_ids['Docs']}/visibility",
            headers=HEADERS,
            json={"is_visible": False},
        )
        self.assertEqual(hidden.status_code, 200)
        empty_page = self.client.get(
            CATEGORIES, params={"status": "published", "limit": 1, "offset": 1}
        ).json()
        self.assertEqual(
            empty_page,
            {
                "items": [],
                "total": 1,
                "has_more": False,
                "counts": {"all": 3, "published": 1, "hidden": 2},
            },
        )
        hidden_page = self.client.get(CATEGORIES, params={"status": "hidden"}).json()
        self.assertEqual([row["name_en"] for row in hidden_page["items"]], ["Design", "Docs"])
        self.assertEqual(hidden_page["total"], 2)
        self.assertEqual(hidden_page["counts"], {"all": 3, "published": 1, "hidden": 2})

    def test_delete_category_requires_auth_and_allowed_origin(self) -> None:
        self.assertEqual(self.client.delete(f"{CATEGORIES}/1", headers=HEADERS).status_code, 401)
        self.login()
        self.assertEqual(self.client.delete(f"{CATEGORIES}/1").status_code, 403)
        foreign = {"Origin": "https://other.example.test"}
        self.assertEqual(self.client.delete(f"{CATEGORIES}/1", headers=foreign).status_code, 403)

    def test_delete_empty_category_removes_it_and_writes_audit(self) -> None:
        self.login()
        created = self.client.post(
            CATEGORIES,
            headers=HEADERS,
            json={"name_vi": "Tài liệu", "name_en": "Docs", "sort_order": 1},
        )
        self.assertEqual(created.status_code, 201)
        category_id = created.json()["id"]
        path = f"{CATEGORIES}/{category_id}"

        deleted = self.client.delete(path, headers=HEADERS)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(CATEGORIES).json()["items"], [])

        missing = self.client.delete(path, headers=HEADERS)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json(), {"detail": "category_not_found"})

        self.assertIsNone(
            self._db_scalar("SELECT id FROM catalog_categories WHERE id = :id", {"id": category_id})
        )
        audit = self._db_rows(
            "SELECT actor_telegram_id, action, entity_type, entity_id "
            "FROM catalog_admin_audit ORDER BY id"
        )
        self.assertEqual(
            audit,
            [
                (42, "create", "category", category_id),
                (42, "delete", "category", category_id),
            ],
        )

    def test_delete_category_with_products_cascades_products(self) -> None:
        self.login()
        created = self.client.post(
            CATEGORIES,
            headers=HEADERS,
            json={"name_vi": "Công cụ", "name_en": "Tools", "sort_order": 2},
        )
        self.assertEqual(created.status_code, 201)
        category_id = created.json()["id"]

        self._db_execute(
            "INSERT INTO catalog_products "
            "(bot_id, category_id, name_vi, name_en, price_vnd, is_visible) "
            "VALUES (1, :category_id, 'SP ẩn', 'Hidden item', 50000, :is_visible)",
            {"category_id": category_id, "is_visible": False},
        )
        product_id = self._db_scalar(
            "SELECT id FROM catalog_products WHERE bot_id = 1 AND category_id = :category_id",
            {"category_id": category_id},
        )
        self.assertIsNotNone(product_id)

        # Create another bot with its own category and product to verify strict bot_id isolation
        self._db_execute(
            "INSERT INTO bots (id, tenant_id, name, slug, status, enabled_modules) "
            "VALUES (2, 1, 'Bot Two', 'bot-two', 'draft', '[\"store\"]')"
        )
        self._db_execute(
            "INSERT INTO catalog_categories "
            "(bot_id, name_vi, name_en, sort_order, is_visible) "
            "VALUES (2, 'Bot 2 Cat', 'Bot 2 Cat', 1, :is_visible)",
            {"is_visible": True},
        )
        other_category_id = self._db_scalar("SELECT id FROM catalog_categories WHERE bot_id = 2")
        self._db_execute(
            "INSERT INTO catalog_products "
            "(bot_id, category_id, name_vi, name_en, price_vnd, is_visible) "
            "VALUES (2, :category_id, 'Bot 2 SP', 'Bot 2 Item', 75000, :is_visible)",
            {"category_id": other_category_id, "is_visible": True},
        )

        deleted = self.client.delete(f"{CATEGORIES}/{category_id}", headers=HEADERS)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(CATEGORIES).json()["items"], [])
        self.assertEqual(self.client.get(PRODUCTS).json()["items"], [])

        self.assertIsNone(
            self._db_scalar("SELECT id FROM catalog_categories WHERE id = :id", {"id": category_id})
        )
        self.assertEqual(
            self._db_scalar(
                "SELECT COUNT(*) FROM catalog_products WHERE category_id = :id",
                {"id": category_id},
            ),
            0,
        )
        self.assertEqual(
            self._db_scalar("SELECT COUNT(*) FROM catalog_categories WHERE bot_id = 2"),
            1,
        )
        self.assertEqual(
            self._db_scalar("SELECT COUNT(*) FROM catalog_products WHERE bot_id = 2"),
            1,
        )
        audit = self._db_rows(
            "SELECT actor_telegram_id, action, entity_type, entity_id "
            "FROM catalog_admin_audit ORDER BY id"
        )
        self.assertEqual(
            audit,
            [
                (42, "create", "category", category_id),
                (42, "delete", "product", product_id),
                (42, "delete", "category", category_id),
            ],
        )

    def test_reorder_categories_resolves_ties_and_preserves_other_items(self) -> None:
        self.login()
        ids = {}
        for name, is_visible in (("First", True), ("MiddleHidden", False), ("Last", True)):
            created = self.client.post(
                CATEGORIES,
                headers=HEADERS,
                json={"name_vi": name, "name_en": name, "sort_order": 0},
            )
            self.assertEqual(created.status_code, 201)
            ids[name] = created.json()["id"]
            if is_visible:
                self.assertEqual(
                    self.client.put(
                        f"{CATEGORIES}/{ids[name]}/visibility",
                        headers=HEADERS,
                        json={"is_visible": True},
                    ).status_code,
                    200,
                )

        self.assertEqual(
            self.client.put(
                f"{CATEGORIES}/order",
                headers=HEADERS,
                json={"category_ids": [ids["First"], ids["First"]]},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                f"{CATEGORIES}/order",
                headers=HEADERS,
                json={"category_ids": [ids["Last"], 999999]},
            ).status_code,
            404,
        )

        reordered = self.client.put(
            f"{CATEGORIES}/order",
            headers=HEADERS,
            json={"category_ids": [ids["Last"], ids["First"]]},
        )
        self.assertEqual(reordered.status_code, 204)

        all_items = self.client.get(CATEGORIES, params={"status": "all"}).json()["items"]
        self.assertEqual(
            [(item["name_en"], item["sort_order"]) for item in all_items],
            [("Last", 0), ("MiddleHidden", 1), ("First", 2)],
        )
        published_items = self.client.get(CATEGORIES, params={"status": "published"}).json()[
            "items"
        ]
        self.assertEqual([item["name_en"] for item in published_items], ["Last", "First"])

        actions = self._db_rows("SELECT action, entity_id FROM catalog_admin_audit ORDER BY id")
        self.assertEqual(
            [(action, entity_id) for action, entity_id in actions if action == "reorder"],
            [("reorder", ids["MiddleHidden"]), ("reorder", ids["First"])],
        )

    def test_bulk_visibility_and_bulk_delete(self) -> None:
        self.login()
        ids = []
        for name in ("Alpha", "Beta", "Gamma"):
            created = self.client.post(
                CATEGORIES,
                headers=HEADERS,
                json={"name_vi": name, "name_en": name, "sort_order": 0},
            )
            self.assertEqual(created.status_code, 201)
            ids.append(created.json()["id"])

        published = self.client.put(
            f"{CATEGORIES}/visibility",
            headers=HEADERS,
            json={"category_ids": ids[:2], "is_visible": True},
        )
        self.assertEqual(published.status_code, 204)
        self.assertEqual(
            self.client.get(CATEGORIES).json()["counts"],
            {"all": 3, "published": 2, "hidden": 1},
        )

        self._db_execute(
            "INSERT INTO catalog_products "
            "(bot_id, category_id, name_vi, name_en, price_vnd, is_visible) "
            "VALUES (1, :category_id, 'SP', 'Item', 10000, :is_visible)",
            {"category_id": ids[0], "is_visible": True},
        )
        product_id = self._db_scalar(
            "SELECT id FROM catalog_products WHERE bot_id = 1 AND category_id = :category_id",
            {"category_id": ids[0]},
        )
        self.assertIsNotNone(product_id)

        deleted = self.client.post(
            f"{CATEGORIES}/bulk-delete",
            headers=HEADERS,
            json={"category_ids": [ids[0], ids[1]]},
        )
        self.assertEqual(deleted.status_code, 204)
        remaining = self.client.get(CATEGORIES).json()
        self.assertEqual([item["id"] for item in remaining["items"]], [ids[2]])
        self.assertEqual(remaining["counts"], {"all": 1, "published": 0, "hidden": 1})
        self.assertEqual(
            self._db_scalar(
                "SELECT COUNT(*) FROM catalog_products WHERE category_id IN (:c0, :c1)",
                {"c0": ids[0], "c1": ids[1]},
            ),
            0,
        )

        delete_audits = self._db_rows(
            "SELECT actor_telegram_id, action, entity_type, entity_id "
            "FROM catalog_admin_audit WHERE action = 'delete' ORDER BY id"
        )
        self.assertEqual(
            delete_audits,
            [
                (42, "delete", "product", product_id),
                (42, "delete", "category", ids[0]),
                (42, "delete", "category", ids[1]),
            ],
        )

        deleted_last = self.client.post(
            f"{CATEGORIES}/bulk-delete",
            headers=HEADERS,
            json={"category_ids": [ids[2]]},
        )
        self.assertEqual(deleted_last.status_code, 204)
        self.assertEqual(
            self.client.get(CATEGORIES).json()["counts"],
            {"all": 0, "published": 0, "hidden": 0},
        )

    def test_logout_revokes_the_token(self) -> None:
        self.login()
        token = self.client.cookies.get(COOKIE_NAME)
        self.assertEqual(self.client.delete(SESSION, headers=HEADERS).status_code, 204)
        self.client.cookies.set(COOKIE_NAME, token)
        self.assertEqual(self.client.get(SESSION).status_code, 401)

    def test_category_search_inline_order_and_options(self) -> None:
        self.assertEqual(self.client.get(f"{CATEGORIES}/options").status_code, 401)
        self.login()

        created = {}
        for name_vi, name_en, order, visible in (
            ("Gói 50% VIP", "VIP 50% Bundle", 30, True),
            ("Bộ dev_kit", "Dev_kit Pack", 10, False),
            ("Tài liệu DevKit", "DevKit Docs", 20, True),
            ("Gói 500k", "500k Plan", 40, False),
        ):
            res = self.client.post(
                CATEGORIES,
                headers=HEADERS,
                json={"name_vi": name_vi, "name_en": name_en, "sort_order": order},
            )
            self.assertEqual(res.status_code, 201)
            cat_id = res.json()["id"]
            created[name_en] = cat_id
            if visible:
                vis_res = self.client.put(
                    f"{CATEGORIES}/{cat_id}/visibility", headers=HEADERS, json={"is_visible": True}
                )
                self.assertEqual(vis_res.status_code, 200)

        options = self.client.get(f"{CATEGORIES}/options")
        self.assertEqual(options.status_code, 200)
        self.assertEqual(
            options.json(),
            [
                {
                    "id": created["Dev_kit Pack"],
                    "name_vi": "Bộ dev_kit",
                    "name_en": "Dev_kit Pack",
                    "is_visible": False,
                },
                {
                    "id": created["DevKit Docs"],
                    "name_vi": "Tài liệu DevKit",
                    "name_en": "DevKit Docs",
                    "is_visible": True,
                },
                {
                    "id": created["VIP 50% Bundle"],
                    "name_vi": "Gói 50% VIP",
                    "name_en": "VIP 50% Bundle",
                    "is_visible": True,
                },
                {
                    "id": created["500k Plan"],
                    "name_vi": "Gói 500k",
                    "name_en": "500k Plan",
                    "is_visible": False,
                },
            ],
        )

        # Literal % matching: should NOT match "500k Plan"
        pct = self.client.get(CATEGORIES, params={"q": " 50% "}).json()
        self.assertEqual([item["name_en"] for item in pct["items"]], ["VIP 50% Bundle"])
        self.assertEqual(pct["counts"], {"all": 1, "published": 1, "hidden": 0})

        # Literal _ matching: should NOT match "DevKit Docs"
        underscore = self.client.get(CATEGORIES, params={"q": "dev_kit"}).json()
        self.assertEqual([item["name_en"] for item in underscore["items"]], ["Dev_kit Pack"])
        self.assertEqual(underscore["counts"], {"all": 1, "published": 0, "hidden": 1})

        # Search matching Vietnamese name across statuses
        vi_search = self.client.get(CATEGORIES, params={"q": "gói", "status": "hidden"}).json()
        self.assertEqual([item["name_en"] for item in vi_search["items"]], ["500k Plan"])
        self.assertEqual(vi_search["counts"], {"all": 2, "published": 1, "hidden": 1})

        # Inline sort order update
        reordered = self.client.put(
            f"{CATEGORIES}/{created['500k Plan']}/order",
            headers=HEADERS,
            json={"sort_order": 5},
        )
        self.assertEqual(reordered.status_code, 200)
        self.assertEqual(reordered.json()["sort_order"], 5)
        self.assertEqual(reordered.json()["product_count"], 0)
        self.assertEqual(
            self.client.put(
                f"{CATEGORIES}/999999/order", headers=HEADERS, json={"sort_order": 1}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"{CATEGORIES}/{created['500k Plan']}/order",
                headers=HEADERS,
                json={"sort_order": -1},
            ).status_code,
            422,
        )

        # Updated options order reflects inline sort order change
        opts_after = [item["name_en"] for item in self.client.get(f"{CATEGORIES}/options").json()]
        self.assertEqual(opts_after[0], "500k Plan")

    def test_products_require_auth_and_allowed_origin(self) -> None:
        self.assertEqual(self.client.get(PRODUCTS).status_code, 401)
        self.assertEqual(self.client.post(PRODUCTS, headers=HEADERS, json={}).status_code, 401)
        self.assertEqual(self.client.delete(f"{PRODUCTS}/1", headers=HEADERS).status_code, 401)
        self.login()
        foreign = {"Origin": "https://other.example.test"}
        self.assertEqual(self.client.post(PRODUCTS, headers=foreign, json={}).status_code, 403)
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/order", headers=foreign, json={"product_ids": [1]}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/visibility",
                headers=foreign,
                json={"product_ids": [1], "is_visible": True},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"{PRODUCTS}/bulk-delete", headers=foreign, json={"product_ids": [1]}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.delete(f"{PRODUCTS}/1", headers=foreign).status_code, 403)

    def test_products_crud_filters_ordering_bulk_and_customer_queries(self) -> None:
        self.login()
        cat_a = self.client.post(
            CATEGORIES,
            headers=HEADERS,
            json={"name_vi": "AI Tools", "name_en": "AI Tools", "sort_order": 1},
        ).json()
        cat_b = self.client.post(
            CATEGORIES,
            headers=HEADERS,
            json={"name_vi": "Design", "name_en": "Design", "sort_order": 2},
        ).json()
        cat_a_id = cat_a["id"]
        cat_b_id = cat_b["id"]

        # Validation & missing category
        self.assertEqual(
            self.client.post(
                PRODUCTS,
                headers=HEADERS,
                json={
                    "category_id": 999999,
                    "name_vi": "Gói",
                    "name_en": "Plan",
                    "price_vnd": 10000,
                },
            ).status_code,
            404,
        )
        for bad in (
            {"category_id": cat_a_id, "name_vi": "SP", "name_en": "Item", "price_vnd": -5},
            {"category_id": cat_a_id, "name_vi": "   ", "name_en": "Item", "price_vnd": 1000},
            {
                "category_id": cat_a_id,
                "name_vi": "SP",
                "name_en": "Item",
                "description_en": "x" * 3001,
                "price_vnd": 1000,
            },
        ):
            self.assertEqual(self.client.post(PRODUCTS, headers=HEADERS, json=bad).status_code, 422)

        # Price 0 VND is allowed for free products.
        free_resp = self.client.post(
            PRODUCTS,
            headers=HEADERS,
            json={
                "category_id": cat_a_id,
                "name_vi": "Quà miễn phí",
                "name_en": "Free Gift",
                "price_vnd": 0,
            },
        )
        self.assertEqual(free_resp.status_code, 201)
        free_id = free_resp.json()["id"]
        self.assertEqual(free_resp.json()["price_vnd"], 0)
        self.assertEqual(
            self.client.delete(f"{PRODUCTS}/{free_id}", headers=HEADERS).status_code,
            204,
        )

        # Create with emoji preservation & whitespace trimming
        p1_resp = self.client.post(
            PRODUCTS,
            headers=HEADERS,
            json={
                "category_id": cat_a_id,
                "name_vi": " Gói Pro 🚀 ",
                "name_en": " Pro Plan ⚡ ",
                "description_vi": " Giảm 50% hôm nay ",
                "description_en": " Save 50% today ",
                "price_vnd": 199000,
                "sort_order": 20,
            },
        )
        self.assertEqual(p1_resp.status_code, 201)
        p1 = p1_resp.json()
        self.assertEqual(p1["name_vi"], "Gói Pro 🚀")
        self.assertEqual(p1["name_en"], "Pro Plan ⚡")
        self.assertEqual(p1["description_vi"], "Giảm 50% hôm nay")
        self.assertEqual(p1["description_en"], "Save 50% today")
        self.assertEqual(p1["price_vnd"], 199000)
        self.assertEqual(p1["sort_order"], 20)
        self.assertFalse(p1["is_visible"])
        self.assertEqual(p1["category_name_en"], "AI Tools")
        self.assertFalse(p1["category_is_visible"])

        p2 = self.client.post(
            PRODUCTS,
            headers=HEADERS,
            json={
                "category_id": cat_a_id,
                "name_vi": "Bộ dev_kit",
                "name_en": "Dev_kit Starter",
                "description_en": "Fast setup",
                "price_vnd": 99000,
                "sort_order": 10,
            },
        ).json()
        p3 = self.client.post(
            PRODUCTS,
            headers=HEADERS,
            json={
                "category_id": cat_b_id,
                "name_vi": "Mẫu Figma 500k",
                "name_en": "Figma Kit 500k",
                "description_vi": "DevKit chuẩn",
                "price_vnd": 149000,
                "sort_order": 30,
            },
        ).json()

        # Category product_count reflects created products
        cat_counts = {
            item["id"]: item["product_count"]
            for item in self.client.get(CATEGORIES).json()["items"]
        }
        self.assertEqual(cat_counts, {cat_a_id: 2, cat_b_id: 1})

        # Edit product + no-op edit + missing product/category
        edited = self.client.put(
            f"{PRODUCTS}/{p1['id']}",
            headers=HEADERS,
            json={
                "category_id": cat_a_id,
                "name_vi": "Gói Pro 🚀",
                "name_en": "Pro Plan ⚡",
                "description_vi": "Giảm 50% hôm nay",
                "description_en": "Save 50% with dev_kit",
                "price_vnd": 249000,
                "sort_order": 20,
            },
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()["price_vnd"], 249000)
        # No-op edit succeeds without writing extra audit
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/{p1['id']}",
                headers=HEADERS,
                json={
                    "category_id": cat_a_id,
                    "name_vi": "Gói Pro 🚀",
                    "name_en": "Pro Plan ⚡",
                    "description_vi": "Giảm 50% hôm nay",
                    "description_en": "Save 50% with dev_kit",
                    "price_vnd": 249000,
                    "sort_order": 20,
                },
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/999999",
                headers=HEADERS,
                json={
                    "category_id": cat_a_id,
                    "name_vi": "X",
                    "name_en": "X",
                    "price_vnd": 1000,
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/{p1['id']}",
                headers=HEADERS,
                json={
                    "category_id": 999999,
                    "name_vi": "X",
                    "name_en": "X",
                    "price_vnd": 1000,
                },
            ).json(),
            {"detail": "category_not_found"},
        )

        # Publish p1 and p3 via single & bulk endpoints
        self.assertTrue(
            self.client.put(
                f"{PRODUCTS}/{p1['id']}/visibility",
                headers=HEADERS,
                json={"is_visible": True},
            ).json()["is_visible"]
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/visibility",
                headers=HEADERS,
                json={"product_ids": [p3["id"]], "is_visible": True},
            ).status_code,
            204,
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/visibility",
                headers=HEADERS,
                json={"product_ids": [p1["id"], 999999], "is_visible": False},
            ).status_code,
            404,
        )

        # Category filter + counts + pagination
        cat_a_page = self.client.get(
            PRODUCTS, params={"category_id": cat_a_id, "limit": 1, "offset": 0}
        ).json()
        self.assertEqual([item["id"] for item in cat_a_page["items"]], [p2["id"]])
        self.assertEqual(cat_a_page["total"], 2)
        self.assertTrue(cat_a_page["has_more"])
        self.assertEqual(cat_a_page["counts"], {"all": 2, "published": 1, "hidden": 1})

        # Search literal % and _ across name & description
        pct_page = self.client.get(PRODUCTS, params={"q": "50%"}).json()
        self.assertEqual([item["id"] for item in pct_page["items"]], [p1["id"]])
        self.assertEqual(pct_page["counts"], {"all": 1, "published": 1, "hidden": 0})

        underscore_page = self.client.get(PRODUCTS, params={"q": "dev_kit"}).json()
        self.assertEqual([item["id"] for item in underscore_page["items"]], [p2["id"], p1["id"]])
        self.assertEqual(underscore_page["counts"], {"all": 2, "published": 1, "hidden": 1})

        # Inline order & drag reorder
        inline_order = self.client.put(
            f"{PRODUCTS}/{p3['id']}/order", headers=HEADERS, json={"sort_order": 5}
        )
        self.assertEqual(inline_order.status_code, 200)
        self.assertEqual(inline_order.json()["sort_order"], 5)

        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/order",
                headers=HEADERS,
                json={"product_ids": [p1["id"], p1["id"]]},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/order",
                headers=HEADERS,
                json={"product_ids": [p1["id"], 999999]},
            ).status_code,
            404,
        )
        # Global order before drag: p3(5), p2(10), p1(20); reorder published [p1, p3]
        self.assertEqual(
            self.client.put(
                f"{PRODUCTS}/order",
                headers=HEADERS,
                json={"product_ids": [p1["id"], p3["id"]]},
            ).status_code,
            204,
        )
        ordered = self.client.get(PRODUCTS).json()["items"]
        self.assertEqual(
            [(item["id"], item["sort_order"]) for item in ordered],
            [(p1["id"], 5), (p2["id"], 10), (p3["id"], 20)],
        )

        # Customer bot queries only see published products in published categories
        asyncio.run(self._assert_customer_visibility(cat_a_id, p1["id"], p2["id"]))
        self.assertTrue(
            self.client.put(
                f"{CATEGORIES}/{cat_a_id}/visibility", headers=HEADERS, json={"is_visible": True}
            ).json()["is_visible"]
        )
        asyncio.run(
            self._assert_customer_visibility(cat_a_id, p1["id"], p2["id"], cat_visible=True)
        )

        # Single delete and bulk delete
        self.assertEqual(self.client.delete(f"{PRODUCTS}/999999", headers=HEADERS).status_code, 404)
        self.assertEqual(
            self.client.delete(f"{PRODUCTS}/{p2['id']}", headers=HEADERS).status_code, 204
        )
        self.assertEqual(
            self.client.post(
                f"{PRODUCTS}/bulk-delete",
                headers=HEADERS,
                json={"product_ids": [p1["id"], 999999]},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"{PRODUCTS}/bulk-delete",
                headers=HEADERS,
                json={"product_ids": [p1["id"], p3["id"]]},
            ).status_code,
            204,
        )
        self.assertEqual(self.client.get(PRODUCTS).json()["total"], 0)
        cat_counts_after = {
            item["id"]: item["product_count"]
            for item in self.client.get(CATEGORIES).json()["items"]
        }
        self.assertEqual(cat_counts_after, {cat_a_id: 0, cat_b_id: 0})

        product_audits = self._db_rows(
            "SELECT actor_telegram_id, action, entity_id "
            "FROM catalog_admin_audit "
            "WHERE entity_type = 'product' ORDER BY id"
        )
        self.assertEqual(
            product_audits,
            [
                (42, "create", free_id),
                (42, "delete", free_id),
                (42, "create", p1["id"]),
                (42, "create", p2["id"]),
                (42, "create", p3["id"]),
                (42, "edit", p1["id"]),
                (42, "publish", p1["id"]),
                (42, "publish", p3["id"]),
                (42, "reorder", p3["id"]),
                (42, "reorder", p1["id"]),
                (42, "reorder", p3["id"]),
                (42, "delete", p2["id"]),
                (42, "delete", p1["id"]),
                (42, "delete", p3["id"]),
            ],
        )

    async def _assert_customer_visibility(
        self,
        category_id: int,
        published_product_id: int,
        hidden_product_id: int,
        *,
        cat_visible: bool = False,
    ) -> None:
        async with database_engine(self.database_url) as engine:
            repo = CatalogRepository(async_sessionmaker(engine))
            listed = await repo.list_products(category_id, offset=0, limit=20)
            fetched_pub = await repo.get_product(published_product_id)
            fetched_hid = await repo.get_product(hidden_product_id)
            if cat_visible:
                self.assertEqual([item.id for item in listed], [published_product_id])
                self.assertIsNotNone(fetched_pub)
                self.assertEqual(fetched_pub.name_en, "Pro Plan ⚡")
                self.assertIsNone(fetched_hid)
            else:
                self.assertEqual(listed, [])
                self.assertIsNone(fetched_pub)
                self.assertIsNone(fetched_hid)


class ProductValidatorTests(TestCase):
    def test_product_validators_and_change_values(self) -> None:
        self.assertEqual(product_name("  Item 🚀  "), "Item 🚀")
        self.assertEqual(product_description("   "), "")
        self.assertEqual(product_price_vnd(" 50000 "), 50000)
        self.assertEqual(product_price_vnd(0), 0)
        self.assertEqual(product_price_vnd("0"), 0)
        self.assertEqual(product_sort_order("7"), 7)
        self.assertEqual(product_sort_order(0), 0)

        for invalid_price in (-1, True, False, "abc", "99999999999999999999"):
            with self.subTest(invalid_price=invalid_price):
                with self.assertRaises(ValueError):
                    product_price_vnd(invalid_price)

        for invalid_order in (-1, True, "abc", 2**31):
            with self.subTest(invalid_order=invalid_order):
                with self.assertRaises(ValueError):
                    product_sort_order(invalid_order)

        change = ProductChange(
            ProductOperation.CREATE,
            category_id=2,
            name_vi=" SP ",
            name_en=" Item ",
            description_vi=" Mô tả ",
            description_en=" Desc ",
            price_vnd=15000,
            sort_order=3,
        )
        self.assertEqual(
            change.values(),
            {
                "category_id": 2,
                "name_vi": "SP",
                "name_en": "Item",
                "description_vi": "Mô tả",
                "description_en": "Desc",
                "price_vnd": 15000,
                "sort_order": 3,
            },
        )
        with self.assertRaises(ValueError):
            ProductChange(ProductOperation.DELETE, product_id=1).values()
