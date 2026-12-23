from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from resellerbot_studio.config import normalize_database_url_obj


@asynccontextmanager
async def database_engine(
    database_url: URL, *, sqlite_foreign_keys: bool = True
) -> AsyncIterator[AsyncEngine]:
    clean_url, connect_args = normalize_database_url_obj(database_url)
    if clean_url.get_backend_name() == "postgresql":
        engine = create_async_engine(
            clean_url,
            connect_args=connect_args,
            pool_pre_ping=True,
            pool_recycle=240,
        )
    else:
        engine = create_async_engine(clean_url)
        if clean_url.get_backend_name() == "sqlite":
            event.listen(
                engine.sync_engine, "connect", _configure_sqlite_connection(sqlite_foreign_keys)
            )
            event.listen(engine.sync_engine, "begin", _begin_sqlite_transaction)
    try:
        yield engine
    finally:
        await engine.dispose()


def _configure_sqlite_connection(foreign_keys: bool):
    def _on_connect(connection, _connection_record) -> None:
        # Disable pysqlite's implicit transaction handling so SAVEPOINTs roll back with outer txs.
        connection.isolation_level = None
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=30000")
            if foreign_keys:
                cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return _on_connect


def _begin_sqlite_transaction(connection) -> None:
    if connection.get_execution_options().get("isolation_level") == "AUTOCOMMIT":
        return
    connection.exec_driver_sql("BEGIN")
