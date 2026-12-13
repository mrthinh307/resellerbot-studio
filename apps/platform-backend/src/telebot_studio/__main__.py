import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from telebot_studio.bot.commands import register_chat_menu
from telebot_studio.bot.dispatcher import create_dispatcher
from telebot_studio.config import load_bot_token, load_database_url, load_owner_telegram_id
from telebot_studio.db.catalog import CatalogRepository
from telebot_studio.db.engine import database_engine
from telebot_studio.db.migrations import upgrade_database
from telebot_studio.db.user_preferences import UserRepository

logger = logging.getLogger(__name__)


async def main() -> None:
    token = load_bot_token()
    owner_telegram_id = load_owner_telegram_id()
    try:
        async with database_engine(load_database_url()) as engine, Bot(token) as bot:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            dispatcher = create_dispatcher(
                UserRepository(sessions, bot_id=1),
                CatalogRepository(sessions, bot_id=1),
                owner_telegram_id=owner_telegram_id,
            )
            profile = await bot.me()
            await register_chat_menu(bot)
            logger.info("Connected to @%s. Starting polling.", profile.username)
            await dispatcher.start_polling(bot, close_bot_session=False)
    except (TokenValidationError, TelegramUnauthorizedError):
        raise SystemExit("BOT_TOKEN is invalid. Check the token in BotFather.") from None
    except TelegramNetworkError:
        raise SystemExit(
            "Unable to reach Telegram Bot API. Check your network connection."
        ) from None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
