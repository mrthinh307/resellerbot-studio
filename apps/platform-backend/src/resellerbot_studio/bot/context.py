import base64
import binascii
import hashlib
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Protocol
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.config import load_usd_to_vnd_rate
from resellerbot_studio.db.models import BotInstance, BotMenu, BotSetting, CatalogCategory
from resellerbot_studio.menu.actions import action_allowed
from resellerbot_studio.menu.schemas import CategoryColors, MenuButton, MenuConfig

logger = logging.getLogger(__name__)

_TELEGRAM_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
_CHANNEL_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,63}$")
_NUMERIC_CHAT_ID_RE = re.compile(r"^-?\d+$")
_ZALO_PHONE_RE = re.compile(r"^\d{10}$")
_BANNER_DATA_URL_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=\r\n]+)$")
_MAX_BANNER_BYTES = 512_000


def _extract_public_tme_handle(raw: str) -> str | None:
    if not raw or any(char.isspace() for char in raw):
        return None
    if raw.startswith("@") and _CHANNEL_USERNAME_RE.fullmatch(raw[1:]):
        return raw
    lowered = raw.lower()
    if lowered.startswith("t.me/"):
        slug = raw[5:].strip("/")
        return f"@{slug}" if _CHANNEL_USERNAME_RE.fullmatch(slug) else None
    if lowered.startswith(("http://", "https://")):
        parsed = urlsplit(raw)
        if (parsed.hostname or "").lower() in {"t.me", "telegram.me"} and not parsed.query:
            slug = parsed.path.strip("/")
            if _CHANNEL_USERNAME_RE.fullmatch(slug):
                return f"@{slug}"
    return None


def _normalize_channel_url(raw: str) -> str | None:
    if not raw or any(char.isspace() for char in raw):
        return None
    lowered = raw.lower()
    if lowered.startswith(("http://", "https://")):
        parsed = urlsplit(raw)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            return raw
        return None
    if lowered.startswith("t.me/"):
        rest = raw[5:].lstrip("/")
        return f"https://t.me/{rest}" if rest else None
    if raw.startswith("@") and _CHANNEL_USERNAME_RE.fullmatch(raw[1:]):
        return f"https://t.me/{raw[1:]}"
    return None


@dataclass(frozen=True)
class BotContext:
    bot_id: int = 1
    tenant_id: int = 1
    name: str = "Digital Store"
    slug: str = "store"
    status: str = "active"
    owner_telegram_id: int | None = None
    enabled_modules: tuple[str, ...] = ("store",)
    shop_name: str = ""
    tagline: str = ""
    banner_data_url: str | None = None
    banner_file_name: str | None = None
    telegram_support: str = ""
    zalo_support: str = ""
    custom_support_message: str = ""
    channel_link: str = ""
    topic_id: str = ""
    chat_id_or_username: str = ""
    require_channel_join: bool = False
    owner_order_alerts: bool = True
    show_api_key_button: bool = True
    base_currency: str = "locale_default"
    usd_to_vnd_rate: int = 25_000
    catalog_category_rows: int = 4
    catalog_category_columns: int = 2
    category_colors: CategoryColors = field(default_factory=CategoryColors)
    show_out_of_stock_products: bool = True
    completion_templates: dict[str, dict[str, str]] = field(default_factory=dict)
    menu: MenuConfig | None = None
    menu_version: int = 0
    visible_menu_categories: frozenset[int] = frozenset()

    @cached_property
    def effective_menu(self) -> MenuConfig:
        # Templates use the localized labels that depend on BotContext.
        from resellerbot_studio.menu.templates import menu_template

        return self.menu or menu_template("full_store" if self.menu_version == 0 else "blank")

    def allows_action(self, action_type: str) -> bool:
        return action_allowed(
            action_type,
            store_enabled=self.has_module("store"),
            show_api=self.show_api_key_button,
            channel_url=self.channel_url,
            legacy=self.menu_version == 0,
        )

    def menu_rows(self, *, inline: bool) -> list[list[MenuButton]]:
        menu = self.effective_menu
        keyboard = menu.inline_menu if inline else menu.quick_menu
        if not keyboard.enabled:
            return []
        rows = []
        for row in keyboard.rows:
            buttons = [
                button
                for button in row
                if button.visible
                and self.allows_action(button.action.type)
                and (
                    button.action.type != "store.category"
                    or button.action.category_id in self.visible_menu_categories
                )
            ]
            if buttons:
                rows.append(buttons)
        return rows

    def command_enabled(self, name: str) -> bool:
        return any(c.name == name and c.enabled for c in self.effective_menu.commands)

    @property
    def display_name(self) -> str:
        return self.shop_name.strip() or self.name.strip() or "Digital Store"

    def has_module(self, module: str) -> bool:
        return module in self.enabled_modules

    @property
    def telegram_support_handles(self) -> tuple[str, ...]:
        handles: list[str] = []
        seen: set[str] = set()
        for raw in re.split(r"[,;\s]+", self.telegram_support.strip()):
            if not raw:
                continue
            item = raw.strip()
            for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
                if item.lower().startswith(prefix):
                    item = item[len(prefix) :]
                    break
            item = item.strip("/").lstrip("@")
            if _TELEGRAM_HANDLE_RE.fullmatch(item) and item not in seen:
                seen.add(item)
                handles.append(item)
        return tuple(handles)

    @property
    def zalo_support_phone(self) -> str | None:
        phone = self.zalo_support.strip()
        return phone if _ZALO_PHONE_RE.fullmatch(phone) else None

    @property
    def channel_url(self) -> str | None:
        normalized = _normalize_channel_url(self.channel_link.strip())
        if normalized is not None:
            return normalized
        chat = self.chat_id_or_username.strip()
        if chat.startswith("@") and _CHANNEL_USERNAME_RE.fullmatch(chat[1:]):
            return f"https://t.me/{chat[1:]}"
        return None

    @property
    def channel_display_label(self) -> str | None:
        url = self.channel_url
        if url is None:
            return None
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and (parsed.hostname or "").lower() == "t.me"
            and not parsed.query
            and not parsed.fragment
        ):
            slug = parsed.path.strip("/")
            if _CHANNEL_USERNAME_RE.fullmatch(slug):
                return f"@{slug}"
        return url

    @property
    def channel_gate_target(self) -> int | str | None:
        raw = self.chat_id_or_username.strip()
        if raw:
            if _NUMERIC_CHAT_ID_RE.fullmatch(raw):
                return int(raw)
            if raw.startswith("@") and _CHANNEL_USERNAME_RE.fullmatch(raw[1:]):
                return raw
            if _CHANNEL_USERNAME_RE.fullmatch(raw):
                return f"@{raw}"
            handle = _extract_public_tme_handle(raw)
            if handle is not None:
                return handle
        return _extract_public_tme_handle(self.channel_link.strip())

    @property
    def banner_hash(self) -> str | None:
        if not self.banner_data_url:
            return None
        return hashlib.sha256(self.banner_data_url.encode("utf-8")).hexdigest()


def decode_banner_data_url(
    data_url: str, fallback_name: str | None = None
) -> tuple[bytes, str] | None:
    match = _BANNER_DATA_URL_RE.fullmatch(data_url.strip())
    if match is None:
        return None
    subtype, encoded = match.groups()
    cleaned = re.sub(r"[\r\n]+", "", encoded)
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not (0 < len(raw) <= _MAX_BANNER_BYTES):
        return None
    if subtype == "jpeg" and not raw.startswith(b"\xff\xd8\xff"):
        return None
    if subtype == "png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    if subtype == "webp" and not (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"):
        return None
    ext = "jpg" if subtype == "jpeg" else subtype
    name = (fallback_name or "").strip() or f"banner.{ext}"
    return raw, name


class BannerFileIdCache:
    def __init__(self, max_entries: int = 256) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[tuple[int, str], str] = OrderedDict()

    def get(self, bot_id: int, banner_hash: str) -> str | None:
        key = (bot_id, banner_hash)
        file_id = self._entries.get(key)
        if file_id is not None:
            self._entries.move_to_end(key)
        return file_id

    def set(self, bot_id: int, banner_hash: str, file_id: str) -> None:
        key = (bot_id, banner_hash)
        self._entries[key] = file_id
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def delete(self, bot_id: int, banner_hash: str) -> None:
        self._entries.pop((bot_id, banner_hash), None)


class BotContextProvider(Protocol):
    async def load_bot_context(self, bot_id: int) -> BotContext | None: ...


class DatabaseBotContextLoader:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        usd_to_vnd_rate: int | None = None,
    ) -> None:
        self._sessions = session_factory
        self._usd_to_vnd_rate = (
            usd_to_vnd_rate if usd_to_vnd_rate is not None else load_usd_to_vnd_rate()
        )

    async def load_bot_context(self, bot_id: int) -> BotContext | None:
        statement = (
            select(BotInstance, BotSetting, BotMenu.published_config, BotMenu.published_version)
            .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
            .outerjoin(BotMenu, BotMenu.bot_id == BotInstance.id)
            .where(BotInstance.id == bot_id)
        )
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            bot, setting, config, version = row
            menu = None
            visible_categories = frozenset()
            if version is not None:
                try:
                    menu = MenuConfig.model_validate(config)
                except ValidationError:
                    from resellerbot_studio.menu.templates import menu_template

                    menu = menu_template("blank")
                    logger.error("Invalid published menu for bot %s", bot_id)
                    version = max(version, 1)
                if menu and (ids := menu.category_ids()):
                    visible_categories = frozenset(
                        await session.scalars(
                            select(CatalogCategory.id).where(
                                CatalogCategory.bot_id == bot_id,
                                CatalogCategory.id.in_(ids),
                                CatalogCategory.is_visible,
                            )
                        )
                    )
        enabled_modules = tuple(
            module for module in (bot.enabled_modules or ()) if isinstance(module, str)
        )
        context = BotContext(
            bot_id=bot.id,
            tenant_id=bot.tenant_id,
            name=bot.name,
            slug=bot.slug,
            status=bot.status,
            owner_telegram_id=bot.owner_telegram_id,
            enabled_modules=enabled_modules,
            usd_to_vnd_rate=self._usd_to_vnd_rate,
            menu=menu,
            menu_version=version or 0,
            visible_menu_categories=visible_categories,
        )
        if setting is None:
            return context
        return replace(
            context,
            shop_name=setting.shop_name,
            tagline=setting.tagline,
            banner_data_url=setting.banner_data_url,
            banner_file_name=setting.banner_file_name,
            telegram_support=setting.telegram_support,
            zalo_support=setting.zalo_support,
            custom_support_message=setting.custom_support_message,
            channel_link=setting.channel_link,
            topic_id=setting.topic_id,
            chat_id_or_username=setting.chat_id_or_username,
            require_channel_join=setting.require_channel_join,
            owner_order_alerts=bool(setting.owner_order_alerts),
            show_api_key_button=setting.show_api_key_button,
            base_currency=setting.base_currency,
            catalog_category_rows=setting.catalog_category_rows,
            catalog_category_columns=setting.catalog_category_columns,
            category_colors=CategoryColors.model_validate(setting.category_colors or {}),
            show_out_of_stock_products=setting.show_out_of_stock_products,
            completion_templates=dict(setting.completion_templates or {}),
        )


class StaticBotContextLoader:
    def __init__(self, contexts: BotContext | dict[int, BotContext]) -> None:
        if isinstance(contexts, BotContext):
            self._contexts = {contexts.bot_id: contexts}
        else:
            self._contexts = dict(contexts)

    async def load_bot_context(self, bot_id: int) -> BotContext | None:
        return self._contexts.get(bot_id)
