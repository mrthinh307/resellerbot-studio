from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from supermax_store.db.models import UserPreference
from supermax_store.user_language import SUPPORTED_LANGUAGES


class UserRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_language(self, telegram_user_id: int) -> str | None:
        async with self._session_factory() as session:
            user = await session.get(UserPreference, telegram_user_id)
            return user.language if user else None

    async def set_language(self, telegram_user_id: int, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")

        async with self._session_factory.begin() as session:
            dialect = session.get_bind().dialect.name
            insert = postgresql_insert if dialect == "postgresql" else sqlite_insert
            statement = insert(UserPreference).values(
                telegram_user_id=telegram_user_id, language=language
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[UserPreference.telegram_user_id],
                    set_={"language": language, "updated_at": func.current_timestamp()},
                    where=UserPreference.language != language,
                )
            )
