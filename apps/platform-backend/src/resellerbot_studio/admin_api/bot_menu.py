import logging
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from resellerbot_studio.db.bot_menu import BotMenuRepository, MenuError, MenuSnapshot
from resellerbot_studio.db.models import BotInstance
from resellerbot_studio.menu.schemas import MenuConfig, MenuModel
from resellerbot_studio.menu.service import render_welcome
from resellerbot_studio.menu.templates import TEMPLATES, menu_template

logger = logging.getLogger(__name__)


class VersionForm(MenuModel):
    revision: int = Field(ge=0)


class DraftForm(VersionForm):
    config: MenuConfig


def install_menu_routes(app: FastAPI, prefix: str, resolve_active_bot) -> None:
    router = APIRouter(prefix=prefix + "/bots/{bot_id}/menu")

    @app.exception_handler(MenuError)
    async def menu_error(_request: Request, error: MenuError):
        status = {"bot_not_found": 404, "menu_invalid": 422}.get(error.code, 409)
        return JSONResponse(
            {"detail": error.code, "issues": [i.model_dump() for i in error.issues]},
            status_code=status,
        )

    def scoped_bot(
        bot_id: int, active: Annotated[BotInstance, Depends(resolve_active_bot)]
    ) -> BotInstance:
        if bot_id != active.id:
            raise HTTPException(404, detail="bot_not_found")
        return active

    def get_menus(request: Request) -> BotMenuRepository:
        return request.app.state.bot_menus

    Bot = Annotated[BotInstance, Depends(scoped_bot)]
    Menus = Annotated[BotMenuRepository, Depends(get_menus)]

    @router.get("")
    async def read_menu(bot: Bot, menus: Menus) -> MenuSnapshot:
        snapshot, _ = await menus.read(bot.id, tenant_id=bot.tenant_id)
        return snapshot

    @router.get("/templates", response_model_exclude_none=True)
    async def templates(bot: Bot, menus: Menus) -> list[MenuConfig]:
        _, env = await menus.read(bot.id, tenant_id=bot.tenant_id)
        return [menu_template(key, env.actions) for key in TEMPLATES]

    @router.get("/actions")
    async def actions(bot: Bot, menus: Menus) -> tuple[str, ...]:
        _, env = await menus.read(bot.id, tenant_id=bot.tenant_id)
        return env.actions

    @router.post("/preview")
    async def preview(form: DraftForm, bot: Bot, menus: Menus):
        snapshot, env = await menus.read(bot.id, tenant_id=bot.tenant_id, preview=form.config)
        return {
            "issues": snapshot.issues,
            "welcome": {
                lang: render_welcome(
                    form.config,
                    lang,
                    shop_name=env.shop_name,
                    tagline=env.tagline,
                    first_name="Minh",
                    username="minh_demo",
                )
                for lang in ("vi", "en")
            },
        }

    @router.put("/draft")
    async def save(form: DraftForm, bot: Bot, menus: Menus) -> MenuSnapshot:
        return await menus.change(
            bot.id,
            tenant_id=bot.tenant_id,
            revision=form.revision,
            operation="save",
            config=form.config,
        )

    @router.delete("/draft")
    async def discard(form: VersionForm, bot: Bot, menus: Menus) -> MenuSnapshot:
        return await menus.change(
            bot.id, tenant_id=bot.tenant_id, revision=form.revision, operation="discard"
        )

    @router.post("/restore")
    async def restore(form: VersionForm, bot: Bot, menus: Menus) -> MenuSnapshot:
        return await menus.change(
            bot.id, tenant_id=bot.tenant_id, revision=form.revision, operation="restore"
        )

    @router.post("/publish")
    async def publish(form: VersionForm, bot: Bot, menus: Menus, request: Request) -> MenuSnapshot:
        snapshot = await menus.change(
            bot.id, tenant_id=bot.tenant_id, revision=form.revision, operation="publish"
        )
        if bot.status == "active":
            try:
                await request.app.state.bot_runtime.sync_menu_commands(
                    bot.id, tenant_id=bot.tenant_id
                )
            except Exception as error:
                logger.warning("Menu sync pending for bot %s (%s)", bot.id, type(error).__name__)
            snapshot, _ = await menus.read(bot.id, tenant_id=bot.tenant_id)
        return snapshot

    app.include_router(router)
