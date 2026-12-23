from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from resellerbot_studio.menu.actions import ACTIONS, COMMAND_NAMES


class MenuModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


CategoryColor = Literal["default", "success", "danger", "primary"]


class CategoryColors(MenuModel, frozen=True):
    enabled: bool = True
    in_stock: CategoryColor = "success"
    out_of_stock: CategoryColor = "danger"
    empty: CategoryColor = "default"

    def style(self, available: bool | None) -> str | None:
        if not self.enabled:
            return None
        color = self.empty
        if available is not None:
            color = self.in_stock if available else self.out_of_stock
        return None if color == "default" else color


class LocalizedText(MenuModel):
    vi: str = Field(default="", max_length=4096)
    en: str = Field(default="", max_length=4096)


class Welcome(LocalizedText):
    mode: Literal["custom", "default"] = "default"


class MenuAction(MenuModel):
    type: str
    category_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    content: LocalizedText | None = None
    url: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if self.type not in ACTIONS:
            raise ValueError("Unknown action")
        for key, expected in (
            ("category_id", "store.category"),
            ("url", "core.url"),
            ("content", "core.message"),
        ):
            if getattr(self, key) is not None and self.type != expected:
                raise ValueError("Unexpected action payload")
        if self.url:
            parts = urlsplit(self.url)
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username is not None
                or "\\" in self.url
                or any(c.isspace() or ord(c) < 32 for c in self.url)
            ):
                raise ValueError("Expected a public HTTPS link")
            # urlsplit validates the port lazily.
            if parts.port == 0:
                raise ValueError("Invalid port")
        return self


class MenuButton(MenuModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    label: LocalizedText
    visible: bool = True
    action: MenuAction


class Keyboard(MenuModel):
    enabled: bool
    rows: list[Annotated[list[MenuButton], Field(max_length=4)]] = Field(max_length=30)

    @field_validator("rows")
    @classmethod
    def button_count(cls, rows: list[list[MenuButton]]) -> list[list[MenuButton]]:
        if sum(map(len, rows)) > 30:
            raise ValueError("Too many buttons")
        return rows


class InlineMenu(Keyboard):
    show_after_welcome: bool = False


class MenuCommand(MenuModel):
    name: str
    enabled: bool
    description: LocalizedText


class MenuConfig(MenuModel):
    schema_version: Literal[1] = 1
    template_id: Literal["blank", "basic_store", "full_store", "support"]
    welcome: Welcome
    quick_menu: Keyboard
    inline_menu: InlineMenu
    commands: list[MenuCommand] = Field(max_length=len(COMMAND_NAMES))

    @field_validator("commands")
    @classmethod
    def check_commands(cls, commands: list[MenuCommand]) -> list[MenuCommand]:
        if {command.name for command in commands} != COMMAND_NAMES:
            raise ValueError("Expected each supported command exactly once")
        return commands

    def category_ids(self) -> set[int]:
        return {
            button.action.category_id
            for keyboard in (self.quick_menu, self.inline_menu)
            for row in keyboard.rows
            for button in row
            if button.action.category_id is not None
        }


class MenuIssue(MenuModel):
    path: str
    code: str
