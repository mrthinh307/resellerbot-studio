from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, MenuButtonCommands

from telebot_studio.bot.localization import COMMAND_DESCRIPTIONS

SHORTCUT_COMMANDS = {
    "wallet": "wallet",
    "support": "support",
    "api": "api",
    "warranty": "warranty",
}


async def register_chat_menu(
    bot: Bot, *, show_api_key_button: bool = True, store_enabled: bool = True
) -> None:
    excluded: set[str] = set()
    if not show_api_key_button:
        excluded.add("api")
    if not store_enabled:
        excluded.update({"products", "wallet"})

    scope = BotCommandScopeAllPrivateChats()
    for language_code in (None, "vi", "en"):
        descriptions = COMMAND_DESCRIPTIONS[language_code or "en"]
        commands = [
            BotCommand(command=name, description=description)
            for name, description in descriptions.items()
            if name not in excluded
        ]
        await bot.set_my_commands(commands, scope=scope, language_code=language_code)
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
