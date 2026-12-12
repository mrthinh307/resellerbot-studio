import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker

from supermax_store.db.engine import database_engine
from supermax_store.db.migrations import upgrade_database
from supermax_store.db.user_preferences import UserRepository


class UserRepositoryTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        temp_dir = self.enterContext(TemporaryDirectory())
        database_path = Path(temp_dir) / "store.db"
        self.database_url = URL.create("sqlite+aiosqlite", database=database_path.as_posix())
        engine = await self.enterAsyncContext(database_engine(self.database_url))
        await upgrade_database(engine)
        self.users = UserRepository(async_sessionmaker(engine))

    async def test_concurrent_first_selection_keeps_one_preference(self) -> None:
        results = await asyncio.gather(
            self.users.set_language(812345, "vi"),
            self.users.set_language(812345, "en"),
            return_exceptions=True,
        )

        self.assertEqual(results, [None, None])
        self.assertIn(await self.users.get_language(812345), ("vi", "en"))

    async def test_language_persists_after_reopening_database(self) -> None:
        await self.users.set_language(812345, "vi")
        await self.users.set_language(812345, "en")

        async with database_engine(self.database_url) as engine:
            await upgrade_database(engine)
            reopened_users = UserRepository(async_sessionmaker(engine))
            self.assertEqual(await reopened_users.get_language(812345), "en")

    async def test_unsupported_language_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            await self.users.set_language(812345, "fr")
