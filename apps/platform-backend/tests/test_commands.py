from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.methods import DeleteMyCommands, SetChatMenuButton, SetMyCommands

from resellerbot_studio.bot.commands import register_chat_menu
from resellerbot_studio.menu.templates import menu_template


class CommandMenuTests(IsolatedAsyncioTestCase):
    async def test_blank_menu_deletes_every_private_scope_and_resets_button(self) -> None:
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                await register_chat_menu(bot, menu=menu_template("blank"), menu_version=1)

        requests = [call.args[0] for call in telegram.await_args_list]
        self.assertEqual(len(requests), 4)
        for request in requests[:-1]:
            self.assertIsInstance(request, DeleteMyCommands)
            self.assertEqual(request.scope.type, "all_private_chats")
        self.assertEqual([request.language_code for request in requests[:-1]], [None, "vi", "en"])
        self.assertIsInstance(requests[-1], SetChatMenuButton)
        self.assertEqual(requests[-1].menu_button.type, "default")

    async def test_published_commands_keep_order_descriptions_and_respect_gates(self) -> None:
        menu = menu_template("full_store")
        commands = {command.name: command for command in menu.commands}
        commands["menu"].enabled = False
        commands["language"].enabled = False
        commands["support"].description.vi = "VI support"
        commands["support"].description.en = "EN support"
        menu.commands = [
            commands[name]
            for name in (
                "support",
                "api",
                "warranty",
                "menu",
                "start",
                "wallet",
                "products",
                "language",
            )
        ]
        for store, show_api, expected in (
            (False, True, ["support", "start"]),
            (True, False, ["support", "warranty", "start", "wallet", "products"]),
        ):
            async with Bot("123:test") as bot:
                with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                    await register_chat_menu(
                        bot,
                        menu=menu,
                        menu_version=2,
                        store_enabled=store,
                        show_api_key_button=show_api,
                    )

            requests = [call.args[0] for call in telegram.await_args_list]
            self.assertEqual(len(requests), 4)
            for request in requests[:-1]:
                self.assertIsInstance(request, SetMyCommands)
                self.assertEqual([c.command for c in request.commands], expected)
                prefix = "VI" if request.language_code == "vi" else "EN"
                self.assertEqual(request.commands[0].description, f"{prefix} support")
            self.assertEqual(requests[-1].menu_button.type, "commands")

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

    async def test_excludes_api_command_when_api_button_disabled(self) -> None:
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                await register_chat_menu(bot, show_api_key_button=False)

        registrations = [
            call.args[0]
            for call in telegram.await_args_list
            if isinstance(call.args[0], SetMyCommands)
        ]
        self.assertEqual(len(registrations), 3)
        for request in registrations:
            self.assertEqual(
                [command.command for command in request.commands],
                ["start", "menu", "products", "wallet", "support", "warranty", "language"],
            )

    async def test_excludes_store_commands_when_store_disabled(self) -> None:
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                await register_chat_menu(bot, show_api_key_button=True, store_enabled=False)

        registrations = [
            call.args[0]
            for call in telegram.await_args_list
            if isinstance(call.args[0], SetMyCommands)
        ]
        self.assertEqual(len(registrations), 3)
        for request in registrations:
            self.assertEqual(
                [command.command for command in request.commands],
                ["start", "menu", "support", "api", "warranty", "language"],
            )
