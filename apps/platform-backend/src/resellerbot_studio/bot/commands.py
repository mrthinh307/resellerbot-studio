from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    MenuButtonCommands,
    MenuButtonDefault,
)

from resellerbot_studio.menu.actions import COMMAND_ACTIONS, action_allowed
from resellerbot_studio.menu.schemas import MenuConfig
from resellerbot_studio.menu.templates import menu_template


async def register_chat_menu(
    bot: Bot,
    *,
    menu: MenuConfig | None = None,
    menu_version: int = 1,
    show_api_key_button: bool = True,
    store_enabled: bool = True,
) -> bool:
    legacy = menu is None or menu_version == 0
    config = menu or menu_template("full_store")
    enabled = [
        command
        for command in config.commands
        if command.enabled
        and (
            command.name not in COMMAND_ACTIONS
            or action_allowed(
                COMMAND_ACTIONS[command.name],
                store_enabled=store_enabled,
                show_api=show_api_key_button,
                channel_url=None,
                legacy=legacy,
            )
        )
    ]

    scope = BotCommandScopeAllPrivateChats()
    for language_code in (None, "vi", "en"):
        if enabled:
            commands = [
                BotCommand(
                    command=command.name,
                    description=getattr(command.description, language_code or "en"),
                )
                for command in enabled
            ]
            success = await bot.set_my_commands(commands, scope=scope, language_code=language_code)
        else:
            success = await bot.delete_my_commands(scope=scope, language_code=language_code)
        if not success:
            return False
    return await bot.set_chat_menu_button(
        menu_button=MenuButtonCommands() if enabled else MenuButtonDefault()
    )
