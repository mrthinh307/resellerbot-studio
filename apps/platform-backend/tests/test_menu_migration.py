from unittest import IsolatedAsyncioTestCase

from alembic import command
from alembic.config import Config
from db_helpers import prepare_test_database
from sqlalchemy import JSON, column, select, table, text

from resellerbot_studio.config import BACKEND_ROOT
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.menu.templates import menu_template


class MenuMigrationTests(IsolatedAsyncioTestCase):
    async def test_deleted_category_shortcut_cannot_target_replacement(self):
        url = await prepare_test_database(self)
        async with database_engine(url) as engine:
            await upgrade_database(engine)
            async with engine.begin() as conn:
                create = text(
                    "INSERT INTO catalog_categories (bot_id, name_vi, name_en, is_visible) "
                    "VALUES (1, :name, :name, TRUE) RETURNING id"
                )
                old_id = await conn.scalar(create, {"name": "First"})
                await conn.execute(
                    text("DELETE FROM catalog_categories WHERE bot_id=1 AND id=:id"),
                    {"id": old_id},
                )
                new_id = await conn.scalar(create, {"name": "Second"})
                self.assertNotEqual(old_id, new_id)

    async def test_preserves_legacy_layout_and_language(self):
        def previous(connection):
            config = Config(BACKEND_ROOT / "alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "0007_supplier_catalog_sync")

        url = await prepare_test_database(self)
        async with database_engine(url) as engine:
            async with engine.begin() as conn:
                await conn.run_sync(previous)
                await conn.execute(
                    text("UPDATE bot_settings SET show_api_key_button=FALSE WHERE bot_id=1")
                )
                await conn.execute(
                    text(
                        "INSERT INTO user_preferences (bot_id,telegram_user_id,language) VALUES (1,42,'vi')"
                    )
                )
            await upgrade_database(engine)
            menus = table(
                "bot_menus", column("published_config", JSON), column("published_version")
            )
            async with engine.connect() as conn:
                config, version = (await conn.execute(select(menus))).one()
                self.assertEqual(version, 0)
                self.assertEqual(config, menu_template("full_store").model_dump(exclude_none=True))
                self.assertFalse(
                    await conn.scalar(
                        text("SELECT show_api_key_button FROM bot_settings WHERE bot_id=1")
                    )
                )
                self.assertEqual(
                    (
                        await conn.execute(
                            text(
                                "SELECT language,last_menu_version FROM user_preferences WHERE bot_id=1"
                            )
                        )
                    ).one(),
                    ("vi", None),
                )
