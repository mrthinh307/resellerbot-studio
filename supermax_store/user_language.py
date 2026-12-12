from typing import Protocol

SUPPORTED_LANGUAGES = ("vi", "en")


class LanguagePreferences(Protocol):
    async def get_language(self, telegram_user_id: int) -> str | None: ...

    async def set_language(self, telegram_user_id: int, language: str) -> None: ...
