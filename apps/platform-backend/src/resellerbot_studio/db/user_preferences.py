from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import UserPreference
from resellerbot_studio.user_language import SUPPORTED_LANGUAGES


class UserRepository:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], *, bot_id: int = 1
    ) -> None:
        self._session_factory = session_factory
        self._bot_id = bot_id

    @property
    def bot_id(self) -> int:
        return self._bot_id

    def for_bot(self, bot_id: int) -> "UserRepository":
        return UserRepository(self._session_factory, bot_id=bot_id)

    async def get_language(self, telegram_user_id: int) -> str | None:
        async with self._session_factory() as session:
            user = await session.get(UserPreference, (self._bot_id, telegram_user_id))
            return user.language if user else None

    async def get_menu_version(self, telegram_user_id: int) -> int | None:
        async with self._session_factory() as session:
            user = await session.get(UserPreference, (self._bot_id, telegram_user_id))
            return user.last_menu_version if user else None

    async def set_menu_version(self, telegram_user_id: int, version: int) -> None:
        async with self._session_factory.begin() as session:
            await session.execute(
                update(UserPreference)
                .where(
                    UserPreference.bot_id == self._bot_id,
                    UserPreference.telegram_user_id == telegram_user_id,
                    UserPreference.last_menu_version.is_distinct_from(version),
                )
                .values(last_menu_version=version)
            )

    async def set_language(self, telegram_user_id: int, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")

        async with self._session_factory.begin() as session:
            dialect = session.get_bind().dialect.name
            insert = postgresql_insert if dialect == "postgresql" else sqlite_insert
            statement = insert(UserPreference).values(
                bot_id=self._bot_id, telegram_user_id=telegram_user_id, language=language
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[UserPreference.bot_id, UserPreference.telegram_user_id],
                    set_={
                        "language": language,
                        "last_menu_version": None,
                        "updated_at": func.current_timestamp(),
                    },
                    where=UserPreference.language != language,
                )
            )
