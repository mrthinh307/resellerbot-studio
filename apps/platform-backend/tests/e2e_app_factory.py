import re

from fastapi import FastAPI, HTTPException

from telebot_studio.admin_api.app import TelegramBotIdentity, create_app
from telebot_studio.admin_api.settings import load_admin_settings
from telebot_studio.config import load_database_url

_E2E_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{20,}$")


async def _e2e_token_verifier(token: str) -> TelegramBotIdentity:
    cleaned = token.strip()
    if not _E2E_TOKEN_RE.fullmatch(cleaned):
        raise HTTPException(400, detail="invalid_bot_token")
    telegram_bot_id = int(cleaned.split(":", 1)[0])
    return TelegramBotIdentity(telegram_bot_id=telegram_bot_id, username="e2e_verified_bot")


def create_e2e_app() -> FastAPI:
    return create_app(
        load_admin_settings(),
        load_database_url(),
        token_verifier=_e2e_token_verifier,
    )
