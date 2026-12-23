import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from resellerbot_studio.config import load_encryption_key, load_environment, load_owner_telegram_id
from resellerbot_studio.security.secrets import generate_encryption_key

LOCAL_ORIGINS = ("http://127.0.0.1:3000", "http://localhost:3000")


@dataclass(frozen=True)
class AdminSettings:
    owner_id: int | None
    email: str
    password_hash: str = field(repr=False)
    allowed_origins: tuple[str, ...] = LOCAL_ORIGINS
    encryption_key: str = field(default_factory=generate_encryption_key, repr=False)

    @property
    def secure_cookie(self) -> bool:
        return self.allowed_origins[0].startswith("https://")


def load_admin_settings() -> AdminSettings:
    load_environment()
    owner_id = load_owner_telegram_id()
    email = os.getenv("ADMIN_EMAIL", "").strip().casefold()
    password_hash = os.getenv("ADMIN_PASSWORD_HASH", "").strip()
    encryption_key = load_encryption_key()
    origin = os.getenv("ADMIN_WEB_ORIGIN", "").strip().rstrip("/")
    if "@" not in email or not password_hash.startswith("$argon2id$"):
        raise SystemExit("Set ADMIN_EMAIL, ADMIN_PASSWORD_HASH and APP_ENCRYPTION_KEY in .env.")
    if not origin:
        return AdminSettings(owner_id, email, password_hash, LOCAL_ORIGINS, encryption_key)
    try:
        parts = urlsplit(origin)
        local_http = parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
        valid = (local_http or parts.scheme == "https") and bool(parts.hostname)
        valid = valid and not any(
            (parts.username, parts.password, parts.path, parts.query, parts.fragment)
        )
    except ValueError:
        valid = False
    if not valid:
        raise SystemExit("ADMIN_WEB_ORIGIN must be an HTTPS origin or a local HTTP origin.")
    return AdminSettings(owner_id, email, password_hash, (origin,), encryption_key)
