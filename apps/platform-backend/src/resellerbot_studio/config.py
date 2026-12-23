import math
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

from resellerbot_studio.security.secrets import SecretCipher

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parents[1]

_POSTGRES_BACKENDS = {"postgres", "postgresql"}
_SSL_ENABLED_MODES = {"require", "verify-ca", "verify-full", "prefer", "allow"}


def load_environment() -> None:
    load_dotenv(REPO_ROOT / ".env", encoding="utf-8-sig")


def load_bot_token() -> str:
    load_environment()

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN is missing. Set it in the project .env file.")

    return token


def load_owner_telegram_id() -> int | None:
    load_environment()
    value = os.getenv("OWNER_TELEGRAM_ID", "").strip()
    if not value:
        return None
    if len(value) <= 19 and value.isascii() and value.isdecimal():
        user_id = int(value)
        if 0 < user_id <= 2**63 - 1:
            return user_id
    raise SystemExit("OWNER_TELEGRAM_ID must be a positive numeric Telegram user ID.")


def load_encryption_key() -> str:
    load_environment()
    key = os.getenv("APP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise SystemExit("APP_ENCRYPTION_KEY is missing. Generate a Fernet key and set it in .env.")
    try:
        SecretCipher(key)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    return key


def normalize_database_url_obj(url: URL) -> tuple[URL, dict[str, object]]:
    backend = url.get_backend_name()
    if backend in _POSTGRES_BACKENDS:
        query = dict(url.query)
        raw_sslmode = query.pop("sslmode", None)
        query.pop("channel_binding", None)

        sslmode: str | None
        if isinstance(raw_sslmode, tuple):
            sslmode = raw_sslmode[-1].lower() if raw_sslmode else None
        elif isinstance(raw_sslmode, str):
            sslmode = raw_sslmode.lower()
        else:
            sslmode = None

        connect_args: dict[str, object] = {"statement_cache_size": 0}
        host = (url.host or "").lower()
        if sslmode == "disable":
            connect_args["ssl"] = False
        elif sslmode in _SSL_ENABLED_MODES or (sslmode is None and host.endswith(".neon.tech")):
            connect_args["ssl"] = ssl.create_default_context()

        clean_url = url.set(drivername="postgresql+asyncpg", query=query)
        return clean_url, connect_args

    if (
        backend == "sqlite"
        and url.database
        and url.database != ":memory:"
        and not url.database.startswith("file:")
    ):
        database_path = Path(url.database)
        if not database_path.is_absolute():
            database_path = REPO_ROOT / database_path
        return url.set(database=database_path.resolve().as_posix()), {}

    return url, {}


def normalize_database_url(raw_url: str) -> tuple[URL, dict[str, object]]:
    url = make_url(raw_url.strip())
    return normalize_database_url_obj(url)


def load_database_url() -> URL:
    load_environment()
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        raise SystemExit(
            "DATABASE_URL is missing. Set a PostgreSQL/NeonDB connection string in .env."
        )
    url = make_url(raw)
    if url.get_backend_name() in _POSTGRES_BACKENDS:
        return url
    normalized, _ = normalize_database_url_obj(url)
    return normalized


def load_webhook_base_url() -> str | None:
    load_environment()
    raw = os.getenv("TELEGRAM_WEBHOOK_BASE_URL", "").strip()
    if not raw:
        return None
    normalized = raw.rstrip("/")
    try:
        parts = urlsplit(normalized)
        valid = (
            parts.scheme == "https"
            and bool(parts.netloc)
            and bool(parts.hostname)
            and "?" not in normalized
            and "#" not in normalized
            and not any((parts.username, parts.password, parts.query, parts.fragment))
        )
    except ValueError:
        valid = False
    if not valid:
        raise SystemExit(
            "TELEGRAM_WEBHOOK_BASE_URL must be a valid HTTPS URL without credentials, "
            "query, or fragment."
        )
    return f"https://{parts.netloc}{parts.path}"


def load_polling_reconcile_interval() -> float:
    load_environment()
    raw = os.getenv("BOT_RECONCILE_INTERVAL_SECONDS", "").strip()
    if not raw:
        return 15.0
    try:
        interval = float(raw)
    except ValueError:
        raise SystemExit("BOT_RECONCILE_INTERVAL_SECONDS must be a finite number >= 3.0.") from None
    if not math.isfinite(interval) or interval < 3.0:
        raise SystemExit("BOT_RECONCILE_INTERVAL_SECONDS must be a finite number >= 3.0.")
    return interval


def load_supplier_sync_interval() -> float:
    load_environment()
    raw = os.getenv("SUPPLIER_SYNC_INTERVAL_SECONDS", "").strip()
    if not raw:
        return 300.0
    try:
        interval = float(raw)
    except ValueError:
        raise SystemExit(
            "SUPPLIER_SYNC_INTERVAL_SECONDS must be 0 or a finite number >= 30.0."
        ) from None
    if not math.isfinite(interval) or (interval != 0.0 and interval < 30.0):
        raise SystemExit("SUPPLIER_SYNC_INTERVAL_SECONDS must be 0 or a finite number >= 30.0.")
    return interval


def load_usd_to_vnd_rate() -> int:
    load_environment()
    raw = os.getenv("USD_TO_VND_RATE", "").strip()
    if not raw:
        return 25_000
    if len(raw) <= 12 and raw.isascii() and raw.isdecimal():
        rate = int(raw)
        if rate > 0:
            return rate
    raise SystemExit("USD_TO_VND_RATE must be a positive integer.")
