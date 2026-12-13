from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from telebot_studio.bot.context import BannerFileIdCache, BotContext
from telebot_studio.bot.keyboards import language_keyboard, main_menu_keyboard, quick_menu_keyboard
from telebot_studio.bot.localization import (
    CHANNEL_GATE_TEXT,
    inline_menu_text,
    invalid_language_text,
    language_prompt,
    main_menu_text,
)
from telebot_studio.bot.messages import send_welcome_with_banner
from telebot_studio.bot.middlewares import is_channel_member
from telebot_studio.user_language import SUPPORTED_LANGUAGES, LanguagePreferences


async def handle_start(
    message: Message,
    users: LanguagePreferences,
    command: CommandObject,
    bot_context: BotContext,
    banner_cache: BannerFileIdCache | None = None,
) -> None:
    if message.from_user is None:
        return
    language = await users.get_language(message.from_user.id)
    if language is not None and language in SUPPORTED_LANGUAGES:
        if command.command == "menu":
            await message.answer(
                inline_menu_text(language, bot_context),
                reply_markup=main_menu_keyboard(language, bot_context),
            )
        else:
            await send_welcome_with_banner(
                message,
                main_menu_text(language, bot_context),
                quick_menu_keyboard(
                    language,
                    show_api_key_button=bot_context.show_api_key_button,
                    store_enabled=bot_context.has_module("store"),
                ),
                bot_context,
                banner_cache,
            )
        return

    await send_welcome_with_banner(
        message,
        language_prompt(bot_context),
        language_keyboard(),
        bot_context,
        banner_cache,
    )


async def handle_language(message: Message, bot_context: BotContext) -> None:
    await message.answer(language_prompt(bot_context), reply_markup=language_keyboard())


async def handle_language_selection(
    callback: CallbackQuery, users: LanguagePreferences, bot_context: BotContext
) -> None:
    language = (callback.data or "").removeprefix("language:")
    if language not in SUPPORTED_LANGUAGES:
        current_language = await users.get_language(callback.from_user.id)
        alert_language = current_language if current_language in SUPPORTED_LANGUAGES else "en"
        await callback.answer(invalid_language_text(alert_language), show_alert=True)
        return

    await callback.answer()
    message = callback.message
    if isinstance(message, Message):
        try:
            await message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest as error:
            if "message is not modified" not in error.message.lower():
                raise
            return

    await users.set_language(callback.from_user.id, language)
    if isinstance(message, Message):
        await message.answer(
            main_menu_text(language, bot_context),
            reply_markup=quick_menu_keyboard(
                language,
                show_api_key_button=bot_context.show_api_key_button,
                store_enabled=bot_context.has_module("store"),
            ),
        )


async def handle_gate_check(
    callback: CallbackQuery,
    users: LanguagePreferences,
    bot_context: BotContext,
    banner_cache: BannerFileIdCache | None = None,
) -> None:
    language = await users.get_language(callback.from_user.id)
    saved_language = language if language in SUPPORTED_LANGUAGES else None
    alert_language = saved_language or "en"
    target = bot_context.channel_gate_target
    if bot_context.require_channel_join and target is not None and callback.bot is not None:
        if not await is_channel_member(callback.bot, target, callback.from_user.id):
            await callback.answer(
                CHANNEL_GATE_TEXT[alert_language]["still_not_joined"], show_alert=True
            )
            return

    await callback.answer(CHANNEL_GATE_TEXT[alert_language]["verified"])
    message = callback.message
    if not isinstance(message, Message):
        return
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error).lower():
            raise

    if saved_language is not None:
        await send_welcome_with_banner(
            message,
            main_menu_text(saved_language, bot_context),
            quick_menu_keyboard(
                saved_language,
                show_api_key_button=bot_context.show_api_key_button,
                store_enabled=bot_context.has_module("store"),
            ),
            bot_context,
            banner_cache,
        )
    else:
        await send_welcome_with_banner(
            message,
            language_prompt(bot_context),
            language_keyboard(),
            bot_context,
            banner_cache,
        )


def create_onboarding_router() -> Router:
    router = Router(name="onboarding")
    router.message.register(
        handle_start,
        Command("start", "menu"),
        F.chat.type == ChatType.PRIVATE,
    )
    router.message.register(
        handle_language,
        Command("language"),
        F.chat.type == ChatType.PRIVATE,
    )
    router.callback_query.register(
        handle_language_selection,
        F.data.startswith("language:"),
        F.message.chat.type == ChatType.PRIVATE,
    )
    router.callback_query.register(
        handle_gate_check,
        F.data == "gate:check",
        F.message.chat.type == ChatType.PRIVATE,
    )
    return router
