from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import SetChatMenuButton, SetMyCommands

from telebot_studio.bot.commands import register_chat_menu


class CommandMenuTests(IsolatedAsyncioTestCase):
    async def test_registers_private_commands_and_sets_the_menu_button(self) -> None:
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                await register_chat_menu(bot)

        requests = [call.args[0] for call in telegram.await_args_list]
        registrations = {
            request.language_code: request
            for request in requests
            if isinstance(request, SetMyCommands)
        }
        self.assertEqual(registrations.keys(), {None, "vi", "en"})
        for request in registrations.values():
            self.assertEqual(request.scope.type, "all_private_chats")
            self.assertEqual(
                [command.command for command in request.commands],
                ["start", "menu", "products", "wallet", "support", "api", "warranty", "language"],
            )
        self.assertEqual(registrations["vi"].commands[2].description, "Xem sản phẩm")
        self.assertEqual(registrations["en"].commands[2].description, "Browse products")
        self.assertEqual(registrations[None].commands, registrations["en"].commands)
        self.assertIsInstance(requests[-1], SetChatMenuButton)
        self.assertEqual(requests[-1].menu_button.type, "commands")
