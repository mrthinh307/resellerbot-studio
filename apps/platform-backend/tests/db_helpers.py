import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from sqlalchemy import text
from sqlalchemy.engine import URL

from resellerbot_studio.db.engine import database_engine

# The test runner sets this only for an explicit PostgreSQL run.
postgres_url: URL | None = None


async def _reset_postgres_schema(url: URL) -> None:
    async with database_engine(url) as engine:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))


async def prepare_test_database(test_case: TestCase, filename: str = "test.db") -> URL:
    if postgres_url is not None:
        await _reset_postgres_schema(postgres_url)
        return postgres_url

    temp_dir = test_case.enterContext(TemporaryDirectory())
    database_path = Path(temp_dir) / filename
    return URL.create("sqlite+aiosqlite", database=database_path.as_posix())


def prepare_sync_test_database(test_case: TestCase, filename: str = "test.db") -> URL:
    if postgres_url is not None:
        asyncio.run(_reset_postgres_schema(postgres_url))
        return postgres_url

    temp_dir = test_case.enterContext(TemporaryDirectory())
    database_path = Path(temp_dir) / filename
    return URL.create("sqlite+aiosqlite", database=database_path.as_posix())
