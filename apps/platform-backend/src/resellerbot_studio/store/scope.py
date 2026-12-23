from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

INT64_MAX = 2**63 - 1
STORE_MODULE_NAME = "store"

ActorKind = Literal["customer", "admin_web", "telegram_owner", "webhook", "worker", "system"]
_ALLOWED_ACTOR_KINDS: frozenset[str] = frozenset(
    {"customer", "admin_web", "telegram_owner", "webhook", "worker", "system"}
)


class InvalidStoreScopeError(ValueError):
    """Raised when a StoreScope is constructed with invalid tenant, bot, or actor metadata."""

    code = "invalid_store_scope"


class StoreModuleDisabledError(Exception):
    """Raised when a new customer purchase or store operation runs while store is disabled."""

    code = "store_module_disabled"

    def __init__(self, message: str = "The store module is not enabled for this bot.") -> None:
        super().__init__(message)


def _validate_positive_int64(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidStoreScopeError(f"{name} must be a positive integer.")
    if value <= 0 or value > INT64_MAX:
        raise InvalidStoreScopeError(f"{name} must be between 1 and {INT64_MAX}.")
    return value


@dataclass(frozen=True)
class StoreScope:
    """Validated per-bot, per-tenant execution scope for store operations."""

    bot_id: int
    tenant_id: int
    actor_kind: ActorKind
    actor_id: str | None = None

    def __post_init__(self) -> None:
        _validate_positive_int64(self.bot_id, "bot_id")
        _validate_positive_int64(self.tenant_id, "tenant_id")
        if self.actor_kind not in _ALLOWED_ACTOR_KINDS:
            raise InvalidStoreScopeError(f"Unsupported actor_kind: {self.actor_kind!r}.")
        if self.actor_id is not None:
            if not isinstance(self.actor_id, str):
                raise InvalidStoreScopeError("actor_id must be a string when provided.")
            cleaned = self.actor_id.strip()
            if not cleaned or len(cleaned) > 64:
                raise InvalidStoreScopeError("actor_id must be 1..64 non-blank characters.")


def is_store_module_enabled(enabled_modules: Iterable[str] | None) -> bool:
    if enabled_modules is None:
        return False
    return STORE_MODULE_NAME in enabled_modules


def require_store_module(enabled_modules: Iterable[str] | None) -> None:
    """Guard new purchases and storefront actions.

    Admin refund and reconciliation paths intentionally bypass this guard so
    operators can settle existing orders even when the store module is paused.
    """
    if not is_store_module_enabled(enabled_modules):
        raise StoreModuleDisabledError()
