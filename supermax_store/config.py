import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///./supermax_store.db"


def load_environment() -> None:
    load_dotenv(PROJECT_ROOT / ".env", encoding="utf-8-sig")


def load_bot_token() -> str:
    load_environment()

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN is missing. Set it in the project .env file.")

    return token


def load_database_url() -> URL:
    load_environment()
    url = make_url(os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL).strip())
    if (
        url.get_backend_name() == "sqlite"
        and url.database
        and url.database != ":memory:"
        and not url.database.startswith("file:")
    ):
        database_path = PROJECT_ROOT / url.database
        return url.set(database=database_path.resolve().as_posix())
    return url
