import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from db_helpers import prepare_test_database
from sqlalchemy import text
from sqlalchemy.engine import URL, Connection
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio import config
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.platform import PlatformRepository, TenantCreateStatus


class Migration0005Tests(IsolatedAsyncioTestCase):
    @staticmethod
    def _upgrade_to_0004(connection: Connection) -> None:
        alembic = Config(config.BACKEND_ROOT / "alembic.ini")
        alembic.attributes["connection"] = connection
        command.upgrade(alembic, "0004_admin_web_sessions")

    @staticmethod
    def _upgrade_with_cli(revision: str) -> None:
        command.upgrade(Config(config.BACKEND_ROOT / "alembic.ini"), revision)

    async def test_alembic_cli_migrates_populated_sqlite_catalog(self) -> None:
        temp_dir = self.enterContext(TemporaryDirectory())
        database_path = Path(temp_dir) / "alembic_cli.db"
        url = URL.create("sqlite+aiosqlite", database=database_path.as_posix())
        raw_url = url.render_as_string(hide_password=False)

        with patch.dict(os.environ, {"DATABASE_URL": raw_url}, clear=False):
            await asyncio.to_thread(self._upgrade_with_cli, "0004_admin_web_sessions")
            async with database_engine(url) as engine:
                async with engine.begin() as connection:
                    await connection.execute(
                        text(
                            "INSERT INTO catalog_categories (name_vi, name_en, is_visible) "
                            "VALUES ('Công cụ', 'Tools', TRUE)"
                        )
                    )
                    category_id = await connection.scalar(
                        text("SELECT id FROM catalog_categories LIMIT 1")
                    )
                    await connection.execute(
                        text(
                            "INSERT INTO catalog_products "
                            "(category_id, name_vi, name_en, price_vnd, is_visible) "
                            "VALUES (:category_id, 'Gói', 'Plan', 10000, TRUE)"
                        ),
                        {"category_id": category_id},
                    )

            await asyncio.to_thread(self._upgrade_with_cli, "head")

            async with database_engine(url) as engine:
                async with engine.connect() as connection:
                    self.assertEqual(
                        await connection.scalar(text("SELECT bot_id FROM catalog_products")), 1
                    )
                    self.assertEqual(
                        (await connection.execute(text("PRAGMA foreign_key_check"))).all(), []
                    )

    async def test_migrates_legacy_supermax_data_to_tenant_1_and_bot_1(self) -> None:
        url = await prepare_test_database(self, "migration_0005.db")
        async with database_engine(url) as engine:
            async with engine.begin() as connection:
                await connection.run_sync(self._upgrade_to_0004)
                await connection.execute(
                    text(
                        "INSERT INTO user_preferences (telegram_user_id, language) "
                        "VALUES (9001, 'vi')"
                    )
                )
                await connection.execute(
                    text(
                        "INSERT INTO catalog_categories (name_vi, name_en, is_visible) "
                        "VALUES ('Tài khoản AI', 'AI Accounts', TRUE)"
                    )
                )
                cat_id = await connection.scalar(text("SELECT id FROM catalog_categories LIMIT 1"))
                await connection.execute(
                    text(
                        "INSERT INTO catalog_products "
                        "(category_id, name_vi, name_en, price_vnd, is_visible) "
                        "VALUES (:cat_id, 'Claude Pro', 'Claude Pro', 450000, TRUE)"
                    ),
                    {"cat_id": cat_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO catalog_admin_audit "
                        "(actor_telegram_id, action, entity_type, entity_id) "
                        "VALUES (42, 'create', 'category', :cat_id)"
                    ),
                    {"cat_id": cat_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO admin_web_sessions "
                        "(token_hash, owner_telegram_id, expires_at) "
                        "VALUES ('legacyhash', 42, 9999999999)"
                    )
                )

            await upgrade_database(engine)

            async with engine.connect() as connection:
                self.assertEqual(
                    await connection.scalar(text("SELECT version_num FROM alembic_version")),
                    "0017_allow_zero_price",
                )
                tenant_row = (
                    await connection.execute(
                        text("SELECT id, slug, name, status FROM tenants WHERE id = 1")
                    )
                ).one()
                self.assertEqual(
                    tuple(tenant_row), (1, "supermax-store", "SUPER MAX STORE", "active")
                )

                bot_row = (
                    await connection.execute(
                        text("SELECT id, tenant_id, slug, name FROM bots WHERE id = 1")
                    )
                ).one()
                self.assertEqual(tuple(bot_row), (1, 1, "supermax-store", "SUPER MAX STORE"))

                self.assertEqual(
                    await connection.scalar(
                        text("SELECT shop_name FROM bot_settings WHERE bot_id = 1")
                    ),
                    "SUPER MAX STORE",
                )
                self.assertEqual(
                    await connection.scalar(
                        text("SELECT bot_id FROM user_preferences WHERE telegram_user_id = 9001")
                    ),
                    1,
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT bot_id FROM catalog_categories")),
                    1,
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT bot_id FROM catalog_products")),
                    1,
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT bot_id FROM catalog_admin_audit")),
                    1,
                )
                self.assertEqual(
                    await connection.scalar(text("SELECT COUNT(*) FROM admin_web_sessions")),
                    0,
                )

            platform = PlatformRepository(async_sessionmaker(engine))
            status, tenant_two = await platform.create_tenant_with_owner(
                name="Merchant Two",
                slug="merchant-two",
                max_bots=2,
                owner_email="merchant2@example.test",
                owner_password_hash="$argon2id$stub",
                owner_display_name="Merchant Two",
            )
            self.assertEqual(status, TenantCreateStatus.CREATED)
            assert tenant_two is not None
            self.assertGreater(tenant_two.tenant.id, 1)
