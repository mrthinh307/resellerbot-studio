"""Action identifiers shared by the editor and Telegram handlers."""

CORE_ACTIONS = (
    "core.profile",
    "core.support",
    "core.language",
    "core.channel",
    "core.message",
    "core.url",
)
STORE_ACTIONS = (
    "store.catalog",
    "store.category",
    "store.wallet",
    "store.orders",
    "store.warranty",
    "store.api",
)
ACTIONS = CORE_ACTIONS + STORE_ACTIONS
COMMAND_ACTIONS = {
    "products": "store.catalog",
    "wallet": "store.wallet",
    "support": "core.support",
    "warranty": "store.warranty",
    "api": "store.api",
}
COMMAND_NAMES = {"start", "language", "menu", *COMMAND_ACTIONS}


def action_allowed(
    action_type: str,
    *,
    store_enabled: bool,
    show_api: bool,
    channel_url: str | None,
    legacy: bool = False,
) -> bool:
    if action_type == "core.channel":
        return bool(channel_url)
    if action_type == "store.api" and not show_api:
        return False
    if legacy and action_type in {"store.api", "store.warranty"}:
        return True
    if action_type in STORE_ACTIONS:
        return store_enabled
    return action_type in CORE_ACTIONS
