import argparse
import asyncio
import logging
import math
from collections.abc import Sequence

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from telebot_studio.bot.commands import register_chat_menu
from telebot_studio.bot.context import DatabaseBotContextLoader
from telebot_studio.bot.dispatcher import create_dispatcher
from telebot_studio.bot.runtime import MultiPollingRunner
from telebot_studio.config import (
    load_bot_token,
    load_database_url,
    load_encryption_key,
    load_owner_telegram_id,
    load_polling_reconcile_interval,
    load_supplier_sync_interval,
)
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.db.engine import database_engine
from telebot_studio.db.migrations import upgrade_database
from telebot_studio.db.user_preferences import UserRepository
from telebot_studio.security.secrets import SecretCipher

logger = logging.getLogger(__name__)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Telegram bot polling runtime.")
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


async def _run_legacy_env() -> None:
    token = load_bot_token()
    owner_telegram_id = load_owner_telegram_id()
    try:
        async with database_engine(load_database_url()) as engine, Bot(token) as bot:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            context_loader = DatabaseBotContextLoader(sessions)
            bot_context = await context_loader.load_bot_context(1)
            dispatcher = create_dispatcher(
                UserRepository(sessions, bot_id=1),
                CatalogRepository(sessions, bot_id=1),
                owner_telegram_id=owner_telegram_id,
                bot_context=bot_context,
                context_loader=context_loader if bot_context is not None else None,
                session_factory=sessions,
            )
            profile = await bot.me()
            store_enabled = bot_context is None or "store" in bot_context.enabled_modules
            show_api_key_button = True if bot_context is None else bot_context.show_api_key_button
            await register_chat_menu(
                bot,
                show_api_key_button=show_api_key_button,
                store_enabled=store_enabled,
            )
            logger.info("Connected to @%s (legacy bot_id=1). Starting polling.", profile.username)
            await dispatcher.start_polling(bot, close_bot_session=False)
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
        runner = MultiPollingRunner(
            sessions,
            cipher,
            bot_id=bot_id,
            reconcile_interval=reconcile_interval,
            supplier_sync_interval=supplier_sync_interval,
        )
        await runner.run_forever()


async def main(argv: Sequence[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.legacy_env:
        await _run_legacy_env()
        return

    reconcile_interval = (
        args.reconcile_interval
        if args.reconcile_interval is not None
        else load_polling_reconcile_interval()
    )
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
