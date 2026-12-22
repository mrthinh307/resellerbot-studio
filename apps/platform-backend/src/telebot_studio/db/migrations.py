from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from telebot_studio.config import BACKEND_ROOT

LATEST_MIGRATION_REVISION = "0016_out_of_stock_visibility"
_MIGRATION_LOCK_KEY = 734219851


def _upgrade(connection: Connection) -> None:
    config = Config(BACKEND_ROOT / "alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


async def upgrade_database(engine: AsyncEngine) -> None:
    # Both the bot and the Admin API can start against the same database.
    if engine.dialect.name == "sqlite":
        async with engine.connect() as connection:
            raw_conn = await connection.execution_options(isolation_level="AUTOCOMMIT")
            await raw_conn.exec_driver_sql("PRAGMA busy_timeout=30000")
            await raw_conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            try:
                await raw_conn.exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    await raw_conn.run_sync(_upgrade)
                except BaseException:
                    await raw_conn.exec_driver_sql("ROLLBACK")
                    raise
                else:
                    await raw_conn.exec_driver_sql("COMMIT")
            finally:
                await raw_conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        return

    async with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            await connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({_MIGRATION_LOCK_KEY})")
        await connection.run_sync(_upgrade)
