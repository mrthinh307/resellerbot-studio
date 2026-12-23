import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from resellerbot_studio.config import load_database_url, normalize_database_url_obj
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.models import Base

config = context.config

if config.cmd_opts is not None and config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url, _ = normalize_database_url_obj(load_database_url())
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_sync_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    async with database_engine(load_database_url(), sqlite_foreign_keys=False) as engine:
        async with engine.connect() as connection:
            await connection.run_sync(run_sync_migrations)


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is None:
        asyncio.run(run_async_migrations())
    else:
        run_sync_migrations(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
