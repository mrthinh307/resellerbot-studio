from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.context import BotContext
from resellerbot_studio.db.bot_config import _bot_filters, _lock_bot
from resellerbot_studio.db.models import BotInstance, BotMenu, BotSetting, CatalogCategory
from resellerbot_studio.menu.actions import ACTIONS, action_allowed
from resellerbot_studio.menu.schemas import MenuConfig, MenuIssue
from resellerbot_studio.menu.service import menu_issues


class MenuError(Exception):
    def __init__(self, code: str, issues: list[MenuIssue] | None = None):
        super().__init__(code)
        self.code = code
        self.issues = issues or []


@dataclass(frozen=True)
class MenuSnapshot:
    draft_config: dict | None
    published_config: dict
    revision: int
    published_version: int
    commands_synced_version: int | None
    has_previous: bool
    issues: list[MenuIssue]


@dataclass(frozen=True)
class MenuEnvironment:
    shop_name: str
    tagline: str
    actions: tuple[str, ...]

    @classmethod
    def from_bot(cls, bot: BotInstance, settings: BotSetting | None):
        channel = BotContext(
            channel_link=settings.channel_link if settings else "",
            chat_id_or_username=settings.chat_id_or_username if settings else "",
        ).channel_url
        actions = tuple(
            action
            for action in ACTIONS
            if action_allowed(
                action,
                store_enabled="store" in bot.enabled_modules,
                show_api=settings is None or settings.show_api_key_button,
                channel_url=channel,
            )
        )
        return cls(
            (settings.shop_name.strip() if settings else "") or bot.name,
            settings.tagline if settings else "",
            actions,
        )


async def _categories(session: AsyncSession, bot_id: int, config: MenuConfig) -> dict[int, bool]:
    ids = config.category_ids()
    if not ids:
        return {}
    result = await session.execute(
        select(CatalogCategory.id, CatalogCategory.is_visible).where(
            CatalogCategory.bot_id == bot_id, CatalogCategory.id.in_(ids)
        )
    )
    return dict(result.all())


class BotMenuRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self._sessions = sessions

    async def read(
        self, bot_id: int, *, tenant_id: int, preview: MenuConfig | None = None
    ) -> tuple[MenuSnapshot, MenuEnvironment]:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(BotInstance, BotSetting, BotMenu)
                    .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
                    .join(BotMenu, BotMenu.bot_id == BotInstance.id)
                    .where(*_bot_filters(bot_id, tenant_id))
                )
            ).one_or_none()
            if row is None:
                raise MenuError("bot_not_found")
            bot, setting, menu = row
            env = MenuEnvironment.from_bot(bot, setting)
            return await self._snapshot(session, menu, env, preview), env

    async def _snapshot(
        self,
        session: AsyncSession,
        menu: BotMenu,
        env: MenuEnvironment,
        preview: MenuConfig | None = None,
    ) -> MenuSnapshot:
        draft = (
            MenuConfig.model_validate(menu.draft_config) if menu.draft_config is not None else None
        )
        published = MenuConfig.model_validate(menu.published_config)
        config = preview or draft or published
        categories = await _categories(session, menu.bot_id, config)
        issues = menu_issues(
            config, shop_name=env.shop_name, tagline=env.tagline, categories=categories
        )
        return MenuSnapshot(
            menu.draft_config,
            menu.published_config,
            menu.revision,
            menu.published_version,
            menu.commands_synced_version,
            menu.previous_config is not None,
            issues,
        )

    async def change(
        self,
        bot_id: int,
        *,
        tenant_id: int,
        revision: int,
        operation: Literal["save", "discard", "publish", "restore"],
        config: MenuConfig | None = None,
    ) -> MenuSnapshot:
        async with self._sessions.begin() as session:
            bot = await _lock_bot(session, bot_id, tenant_id=tenant_id)
            if bot is None:
                raise MenuError("bot_not_found")
            menu = await session.get(BotMenu, bot_id, with_for_update=True)
            if menu is None:
                raise MenuError("bot_not_found")
            if menu.revision != revision:
                raise MenuError("menu_conflict")
            env = MenuEnvironment.from_bot(bot, await session.get(BotSetting, bot_id))
            if operation == "save":
                assert config is not None
                categories = await _categories(session, bot_id, config)
                if config.category_ids() - categories.keys():
                    issues = menu_issues(
                        config, shop_name=env.shop_name, tagline=env.tagline, categories=categories
                    )
                    raise MenuError("menu_invalid", issues)
                menu.draft_config = config.model_dump(exclude_none=True)
            elif operation == "discard":
                menu.draft_config = None
            elif operation == "restore":
                if menu.previous_config is None:
                    raise MenuError("menu_no_previous")
                menu.draft_config = menu.previous_config
            else:
                if menu.draft_config is None:
                    raise MenuError("menu_no_draft")
                snapshot = await self._snapshot(session, menu, env)
                if snapshot.issues:
                    raise MenuError("menu_invalid", snapshot.issues)
                menu.previous_config = menu.published_config
                menu.published_config = menu.draft_config
                menu.draft_config = None
                menu.published_version += 1
                menu.published_at = datetime.now(UTC)
                menu.commands_synced_version = None
            menu.revision += 1
            return await self._snapshot(session, menu, env)
