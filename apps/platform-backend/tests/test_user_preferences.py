import asyncio
from unittest import IsolatedAsyncioTestCase

from db_helpers import prepare_test_database
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.platform import PlatformRepository
from resellerbot_studio.db.user_preferences import UserRepository


class UserRepositoryTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database_url = await prepare_test_database(self, "store.db")
        engine = await self.enterAsyncContext(database_engine(self.database_url))
        await upgrade_database(engine)
        self.sessions = async_sessionmaker(engine)
        self.users = UserRepository(self.sessions, bot_id=1)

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
            reopened_users = UserRepository(async_sessionmaker(engine), bot_id=1)
            self.assertEqual(await reopened_users.get_language(812345), "en")

    async def test_same_telegram_user_has_isolated_language_per_bot(self) -> None:
        platform = PlatformRepository(self.sessions)
        _, created = await platform.create_bot(
            1,
            name="Second Bot",
            slug="second-bot",
            bot_token_encrypted=None,
            owner_telegram_id=None,
            status="draft",
            webhook_secret="sec",
        )
        assert created is not None
        bot_two_users = self.users.for_bot(created.bot.id)

        await self.users.set_language(812345, "vi")
        await bot_two_users.set_language(812345, "en")

        self.assertEqual(await self.users.get_language(812345), "vi")
        self.assertEqual(await bot_two_users.get_language(812345), "en")

        await self.users.set_menu_version(812345, 12)
        self.assertEqual(await self.users.get_menu_version(812345), 12)
        self.assertIsNone(await bot_two_users.get_menu_version(812345))
        await self.users.set_language(812345, "en")
        self.assertIsNone(await self.users.get_menu_version(812345))

    async def test_unsupported_language_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            await self.users.set_language(812345, "fr")
