import argparse
import asyncio
import logging
import math
import os
from collections.abc import Sequence
from contextlib import suppress

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.commands import register_chat_menu
from resellerbot_studio.bot.context import DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.runtime import (
    MultiPollingRunner,
    RuntimeTelegramSender,
    sync_published_commands,
)
from resellerbot_studio.config import (
    load_bot_token,
    load_database_url,
    load_encryption_key,
    load_environment,
    load_owner_telegram_id,
    load_polling_reconcile_interval,
    load_supplier_sync_interval,
)
from resellerbot_studio.db.bot_config import BotConfigRepository
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.user_preferences import UserRepository
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers
from resellerbot_studio.suppliers.registry import default_supplier_adapter_factory

logger = logging.getLogger(__name__)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run ResellerBot Studio's Telegram polling runtime."
    )
    parser.add_argument(
        "--bot-id",
        type=int,
        default=None,
        help="Only poll the specified active bot ID from the database.",
    )
    parser.add_argument(
        "--reconcile-interval",
        type=float,
        default=None,
        help="Seconds between database reconciliation checks (minimum 3.0).",
    )
    parser.add_argument(
        "--supplier-sync-interval",
        type=float,
        default=None,
        help="Seconds between supplier catalog auto-syncs (0 disables, or >= 30.0).",
    )
    parser.add_argument(
        "--legacy-env",
        action="store_true",
        help="Run a single bot using BOT_TOKEN from .env bound to bot_id=1.",
    )
    args = parser.parse_args(argv)
    if args.bot_id is not None and args.bot_id < 1:
        parser.error("--bot-id must be a positive integer.")
    if args.reconcile_interval is not None and (
        not math.isfinite(args.reconcile_interval) or args.reconcile_interval < 3.0
    ):
        parser.error("--reconcile-interval must be a finite number >= 3.0.")
    if args.supplier_sync_interval is not None and (
        not math.isfinite(args.supplier_sync_interval)
        or (args.supplier_sync_interval != 0.0 and args.supplier_sync_interval < 30.0)
    ):
        parser.error("--supplier-sync-interval must be 0 or a finite number >= 30.0.")
    return args


type _LegacyMenuState = tuple[int | None, bool, bool]


async def _refresh_legacy_menu(
    bot: Bot, repo: BotConfigRepository, previous: _LegacyMenuState | None = None
) -> _LegacyMenuState | None:
    target = await repo.get_runtime_bot(1, for_sync=True)
    if target is None:
        if previous is None and await register_chat_menu(bot):
            return (None, True, True)
        return previous
    # The environment token may point to a different Telegram bot than the managed token.
    if target.telegram_bot_id is not None and target.telegram_bot_id != bot.id:
        return None
    state = (target.menu_version, target.show_api_key_button, "store" in target.enabled_modules)
    managed = target.status == "active" and target.telegram_bot_id == bot.id
    if state != previous or (managed and target.commands_pending):
        if not await sync_published_commands(bot, target, repo if managed else None):
            return None
    return state


async def _legacy_menu_loop(bot: Bot, repo: BotConfigRepository, interval: float) -> None:
    previous = None
    while True:
        try:
            previous = await _refresh_legacy_menu(bot, repo, previous)
        except Exception as error:
            logger.warning("Could not refresh legacy menu (%s).", type(error).__name__)
        await asyncio.sleep(interval)


def _has_valid_encryption_key() -> bool:
    load_environment()
    raw = os.getenv("APP_ENCRYPTION_KEY", "").strip()
    if not raw:
        return False
    try:
        SecretCipher(raw)
    except ValueError:
        return False
    return True


async def _run_legacy_env(reconcile_interval: float) -> None:
    token = load_bot_token()
    owner_telegram_id = load_owner_telegram_id()
    commerce_enabled = _has_valid_encryption_key()
    if not commerce_enabled:
        logger.warning(
            "APP_ENCRYPTION_KEY is missing or invalid in legacy-env mode; "
            "store job worker and commerce remain disabled."
        )
    try:
        async with database_engine(load_database_url()) as engine, Bot(token) as bot:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            cipher = SecretCipher(load_encryption_key()) if commerce_enabled else None
            context_loader = DatabaseBotContextLoader(sessions)
            bot_context = await context_loader.load_bot_context(1)
            dispatcher = create_dispatcher(
                UserRepository(sessions, bot_id=1),
                CatalogRepository(sessions, bot_id=1),
                owner_telegram_id=owner_telegram_id,
                bot_context=bot_context,
                context_loader=context_loader if bot_context is not None else None,
                session_factory=sessions,
                cipher=cipher,
            )
            profile = await bot.me()
            menu_task = asyncio.create_task(
                _legacy_menu_loop(bot, BotConfigRepository(sessions), reconcile_interval),
                name="resellerbot-legacy-menu",
            )
            worker_stop = asyncio.Event()
            worker_task: asyncio.Task[None] | None = None
            if cipher is not None:
                store_worker = StoreJobWorker(sessions, bot_id=1)
                register_store_job_handlers(
                    store_worker,
                    sessions,
                    cipher,
                    telegram_sender=RuntimeTelegramSender(bots={1: bot}),
                    supplier_adapter_factory=default_supplier_adapter_factory,
                )
                worker_task = asyncio.create_task(
                    store_worker.run_forever(worker_stop),
                    name="resellerbot-legacy-store-worker",
                )
            logger.info("Connected to @%s (legacy bot_id=1). Starting polling.", profile.username)
            try:
                await dispatcher.start_polling(bot, close_bot_session=False)
            finally:
                worker_stop.set()
                menu_task.cancel()
                with suppress(asyncio.CancelledError):
                    await menu_task
                if worker_task is not None:
                    worker_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await worker_task
    except (TokenValidationError, TelegramUnauthorizedError):
        raise SystemExit("BOT_TOKEN is invalid. Check the token in BotFather.") from None
    except TelegramNetworkError:
        raise SystemExit(
            "Unable to reach Telegram Bot API. Check your network connection."
        ) from None


async def _run_multi_polling(
    *,
    bot_id: int | None,
    reconcile_interval: float,
    supplier_sync_interval: float,
) -> None:
    database_url = load_database_url()
    cipher = SecretCipher(load_encryption_key())
    async with database_engine(database_url) as engine:
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine)
        store_worker = StoreJobWorker(sessions, bot_id=bot_id)
        runner = MultiPollingRunner(
            sessions,
            cipher,
            bot_id=bot_id,
            reconcile_interval=reconcile_interval,
            supplier_sync_interval=supplier_sync_interval,
            store_worker=store_worker,
        )
        register_store_job_handlers(
            store_worker,
            sessions,
            cipher,
            telegram_sender=RuntimeTelegramSender(
                runtime_manager=runner.runtime,
                session_factory=sessions,
            ),
            supplier_adapter_factory=default_supplier_adapter_factory,
        )
        await runner.run_forever()


async def main(argv: Sequence[str] | None = None) -> None:
    args = _parse_args(argv)
    reconcile_interval = (
        args.reconcile_interval
        if args.reconcile_interval is not None
        else load_polling_reconcile_interval()
    )
    if args.legacy_env:
        await _run_legacy_env(reconcile_interval)
        return
    supplier_sync_interval = (
        args.supplier_sync_interval
        if args.supplier_sync_interval is not None
        else load_supplier_sync_interval()
    )
    await _run_multi_polling(
        bot_id=args.bot_id,
        reconcile_interval=reconcile_interval,
        supplier_sync_interval=supplier_sync_interval,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
