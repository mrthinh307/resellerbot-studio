import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from resellerbot_studio.bot.context import BannerFileIdCache, BotContext, decode_banner_data_url

logger = logging.getLogger(__name__)
_CAPTION_LIMIT = 1024


async def edit_screen(callback: CallbackQuery, text: str, keyboard: InlineKeyboardMarkup) -> None:
    if not isinstance(callback.message, Message):
        return
    if callback.message.photo or callback.message.text is None:
        await callback.message.answer(text, reply_markup=keyboard)
        return
    try:
        await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error).lower():
            raise
        logger.debug("Ignored repeated button press for user %s", callback.from_user.id)


async def send_welcome_with_banner(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | ReplyKeyboardRemove,
    ctx: BotContext,
    banner_cache: BannerFileIdCache | None = None,
) -> None:
    if not ctx.banner_data_url:
        await message.answer(text, reply_markup=reply_markup, parse_mode=None)
        return

    banner_hash = ctx.banner_hash
    use_caption = len(text) <= _CAPTION_LIMIT
    photo_kwargs = (
        {"caption": text, "reply_markup": reply_markup, "parse_mode": None} if use_caption else {}
    )

    if banner_cache is not None and banner_hash is not None:
        cached_file_id = banner_cache.get(ctx.bot_id, banner_hash)
        if cached_file_id:
            try:
                await message.answer_photo(photo=cached_file_id, **photo_kwargs)
                if not use_caption:
                    await message.answer(text, reply_markup=reply_markup, parse_mode=None)
                return
            except TelegramBadRequest as error:
                logger.warning(
                    "Cached banner file_id rejected for bot %s (%s)",
                    ctx.bot_id,
                    type(error).__name__,
                )
                banner_cache.delete(ctx.bot_id, banner_hash)

    decoded = decode_banner_data_url(ctx.banner_data_url, ctx.banner_file_name)
    if decoded is None:
        await message.answer(text, reply_markup=reply_markup, parse_mode=None)
        return

    raw, filename = decoded
    try:
        sent = await message.answer_photo(
            photo=BufferedInputFile(raw, filename=filename), **photo_kwargs
        )
    except TelegramBadRequest as error:
        logger.warning("Banner upload failed for bot %s (%s)", ctx.bot_id, type(error).__name__)
        await message.answer(text, reply_markup=reply_markup, parse_mode=None)
        return

    photos = getattr(sent, "photo", None)
    if banner_cache is not None and banner_hash is not None and photos:
        file_id = getattr(photos[-1], "file_id", None)
        if isinstance(file_id, str) and file_id:
            banner_cache.set(ctx.bot_id, banner_hash, file_id)

    if not use_caption:
        await message.answer(text, reply_markup=reply_markup, parse_mode=None)
