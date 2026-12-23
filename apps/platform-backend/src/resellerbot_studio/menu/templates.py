from resellerbot_studio.bot.localization import COMMAND_DESCRIPTIONS, MENU_LABELS, QUICK_MENU_LABELS
from resellerbot_studio.menu.actions import ACTIONS, COMMAND_ACTIONS
from resellerbot_studio.menu.schemas import MenuConfig

TEMPLATES = ("blank", "basic_store", "full_store", "support")
_DESTINATIONS = {
    "shop": "store.catalog",
    "support": "core.support",
    "api": "store.api",
    "wallet": "store.wallet",
    "warranty": "store.warranty",
    "orders": "store.orders",
    "profile": "core.profile",
    "language": "core.language",
    "channel": "core.channel",
}
_LAYOUTS = {
    "blank": (),
    "basic_store": (("shop", "support"), ("language",)),
    "support": (("support", "warranty"), ("language",)),
    "full_store": (("shop", "support"), ("wallet", "api"), ("warranty",)),
}
_FULL_INLINE = (
    ("shop",),
    ("profile", "wallet"),
    ("orders", "warranty"),
    ("support", "api"),
    ("language", "channel"),
)


def menu_template(template_id: str, allowed: tuple[str, ...] = ACTIONS) -> MenuConfig:
    quick = _LAYOUTS[template_id]
    inline = _FULL_INLINE if template_id == "full_store" else quick

    def keyboard(layout, labels, prefix):
        rows = []
        for row in layout:
            buttons = [
                {
                    "id": f"{prefix}_{key}",
                    "action": {"type": _DESTINATIONS[key]},
                    "label": {lang: labels[lang][key] for lang in ("vi", "en")},
                }
                for key in row
                if _DESTINATIONS[key] in allowed
            ]
            if buttons:
                rows.append(buttons)
        return {"rows": rows, "enabled": bool(rows)}

    targets = {_DESTINATIONS[key] for row in inline for key in row} & set(allowed)
    enabled = {"start", "menu", "language"} if targets else set()
    enabled.update(name for name, action in COMMAND_ACTIONS.items() if action in targets)
    return MenuConfig.model_validate(
        {
            "template_id": template_id,
            "welcome": {"mode": "default"},
            "quick_menu": keyboard(quick, QUICK_MENU_LABELS, "q"),
            "inline_menu": keyboard(inline, MENU_LABELS, "i"),
            "commands": [
                {
                    "name": name,
                    "enabled": name in enabled,
                    "description": {
                        lang: descriptions[name]
                        for lang, descriptions in COMMAND_DESCRIPTIONS.items()
                    },
                }
                for name in COMMAND_DESCRIPTIONS["en"]
            ],
        }
    )
