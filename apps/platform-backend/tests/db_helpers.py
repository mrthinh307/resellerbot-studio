import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from sqlalchemy import text
from sqlalchemy.engine import URL

from telebot_studio.config import normalize_database_url
from telebot_studio.db.engine import database_engine


async def _reset_postgres_schema(url: URL) -> None:
    async with database_engine(url) as engine:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))


async def prepare_test_database(test_case: TestCase, filename: str = "test.db") -> URL:
    raw = os.getenv("TEST_DATABASE_URL", "").strip()
    if raw:
        url, _ = normalize_database_url(raw)
        await _reset_postgres_schema(url)
        return url

    temp_dir = test_case.enterContext(TemporaryDirectory())
    database_path = Path(temp_dir) / filename
    return URL.create("sqlite+aiosqlite", database=database_path.as_posix())


def prepare_sync_test_database(test_case: TestCase, filename: str = "test.db") -> URL:
    raw = os.getenv("TEST_DATABASE_URL", "").strip()
    if raw:
        url, _ = normalize_database_url(raw)
        asyncio.run(_reset_postgres_schema(url))
        return url

    temp_dir = test_case.enterContext(TemporaryDirectory())
    database_path = Path(temp_dir) / filename
    return URL.create("sqlite+aiosqlite", database=database_path.as_posix())
