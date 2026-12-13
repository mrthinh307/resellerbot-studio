from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from telebot_studio.config import normalize_database_url_obj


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
        if clean_url.get_backend_name() == "sqlite" and sqlite_foreign_keys:
            event.listen(engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
    try:
        yield engine
    finally:
        await engine.dispose()


def _enable_sqlite_foreign_keys(connection, _connection_record) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()
