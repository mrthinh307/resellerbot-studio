import asyncio
import base64
import binascii
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from secrets import token_urlsafe
from typing import Annotated, Literal, NoReturn
from urllib.parse import urlsplit

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from cryptography.fernet import InvalidToken
from fastapi import Body, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.admin_api.auth import COOKIE_NAME, SESSION_TTL, AdminAuth, hash_password
from resellerbot_studio.admin_api.banking import install_banking_routes
from resellerbot_studio.admin_api.bot_menu import install_menu_routes
from resellerbot_studio.admin_api.inventory import install_inventory_routes
from resellerbot_studio.admin_api.orders import install_order_routes
from resellerbot_studio.admin_api.settings import AdminSettings, load_admin_settings
from resellerbot_studio.admin_api.store import install_store_routes
from resellerbot_studio.admin_api.wallets import install_wallet_routes
from resellerbot_studio.bot.runtime import (
    BotRuntimeManager,
    RuntimeTelegramSender,
    WebhookDispatchStatus,
)
from resellerbot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    ProductChange,
    ProductOperation,
    category_name,
    product_description,
    product_name,
)
from resellerbot_studio.config import load_database_url, load_webhook_base_url
from resellerbot_studio.db.admin_sessions import AdminSessionRepository, SessionAuthRow
from resellerbot_studio.db.bot_config import (
    BotActivateStatus,
    BotConfigRepository,
    BotConfigSnapshot,
    BotSetupProgress,
    SupplierSourceResultStatus,
)
from resellerbot_studio.db.bot_menu import BotMenuRepository
from resellerbot_studio.db.catalog import (
    CatalogRepository,
    CategoryDeleteResult,
    ProductAdminRow,
    ProductDeleteResult,
    ProductSaveStatus,
)
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.inventory import derive_inventory_hmac_key
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, CatalogCategory, PlatformUser, SupplierSource
from resellerbot_studio.db.platform import (
    BotCreateStatus,
    BotDeleteStatus,
    BotVerificationStatus,
    BotWithCounts,
    PlatformRepository,
    TenantCreateStatus,
    TenantWithDetails,
    UserCreateStatus,
)
from resellerbot_studio.menu.schemas import CategoryColors
from resellerbot_studio.security.secrets import SecretCipher, mask_secret
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.store.worker_handlers import register_store_job_handlers
from resellerbot_studio.suppliers.base import (
    SupplierAuthError,
    SupplierError,
    SupplierNetworkError,
    SupplierRateLimitError,
    SupplierUnsupportedError,
)
from resellerbot_studio.suppliers.grouping import (
    DIGITAL_AI_GROUPING_PRESET,
    CategoryGroupingConfig,
    CategoryGroupingRule,
    parse_grouping_config,
)
from resellerbot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    default_supplier_adapter_factory,
)
from resellerbot_studio.suppliers.sync import GroupingBucketSummary, SupplierSyncService

PREFIX = "/api/admin"
logger = logging.getLogger(__name__)
CategoryId = Annotated[int, Path(ge=1, le=2**63 - 1)]
ProductId = Annotated[int, Path(ge=1, le=2**63 - 1)]
BotId = Annotated[int, Path(ge=1, le=2**63 - 1)]
SourceId = Annotated[int, Path(ge=1, le=2**63 - 1)]
TenantId = Annotated[int, Path(ge=1, le=2**63 - 1)]
UserId = Annotated[int, Path(ge=1, le=2**63 - 1)]
PositiveId = Annotated[int, Field(ge=1, le=2**63 - 1)]

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BANNER_DATA_URL_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=\r\n]+)$")
_ZALO_PHONE_RE = re.compile(r"^\d{10}$")
_MAX_BANNER_BYTES = 512_000


@dataclass(frozen=True)
class TelegramBotIdentity:
    telegram_bot_id: int
    username: str | None


TokenVerifier = Callable[[str], Awaitable[TelegramBotIdentity]]


async def default_token_verifier(token: str) -> TelegramBotIdentity:
    try:
        async with Bot(token) as bot:
            profile = await bot.get_me()
    except (TokenValidationError, TelegramUnauthorizedError):
        raise HTTPException(400, detail="invalid_bot_token") from None
    except TelegramNetworkError:
        raise HTTPException(502, detail="telegram_unreachable") from None
    return TelegramBotIdentity(telegram_bot_id=profile.id, username=profile.username)


def _unique_positive_ids(value: list[int]) -> list[int]:
    if len(set(value)) != len(value):
        raise ValueError("Duplicate IDs")
    return value


def _validate_slug(value: str) -> str:
    cleaned = value.strip().lower()
    if not _SLUG_RE.fullmatch(cleaned):
        raise ValueError("Invalid slug")
    return cleaned


def _validate_email(value: str) -> str:
    cleaned = value.strip().casefold()
    if len(cleaned) > 254 or not _EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Invalid email")
    return cleaned


def _validate_nonempty_name(value: str, max_len: int = 120) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise ValueError("Invalid name")
    return cleaned


def _validate_banner_data_url(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    match = _BANNER_DATA_URL_RE.fullmatch(stripped)
    if match is None:
        raise HTTPException(400, detail="invalid_banner_image")
    image_format, raw_payload = match.groups()
    compact_payload = raw_payload.replace("\r", "").replace("\n", "")
    if not compact_payload:
        raise HTTPException(400, detail="invalid_banner_image")
    try:
        raw_bytes = base64.b64decode(compact_payload, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(400, detail="invalid_banner_image") from None
    if len(raw_bytes) == 0:
        raise HTTPException(400, detail="invalid_banner_image")
    if len(raw_bytes) > _MAX_BANNER_BYTES:
        raise HTTPException(400, detail="banner_too_large")
    valid_magic = (
        (image_format == "jpeg" and raw_bytes.startswith(b"\xff\xd8\xff"))
        or (image_format == "png" and raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
        or (
            image_format == "webp"
            and len(raw_bytes) >= 12
            and raw_bytes[:4] == b"RIFF"
            and raw_bytes[8:12] == b"WEBP"
        )
    )
    if not valid_magic:
        raise HTTPException(400, detail="invalid_banner_image")
    return f"data:image/{image_format};base64,{compact_payload}"


def _validate_http_url(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 500:
        raise HTTPException(400, detail="invalid_source_url")
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        raise HTTPException(400, detail="invalid_source_url") from None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc or not parts.hostname:
        raise HTTPException(400, detail="invalid_source_url")
    return cleaned


def _validate_zalo_support(value: str) -> str:
    cleaned = value.strip()
    if cleaned and not _ZALO_PHONE_RE.fullmatch(cleaned):
        raise HTTPException(400, detail="invalid_zalo_support")
    return cleaned


def _resolve_token_update(
    bot_token: SecretStr | None, clear_token: bool, cipher: SecretCipher
) -> tuple[bool, str | None]:
    raw_token = bot_token.get_secret_value().strip() if bot_token else ""
    if clear_token:
        return True, None
    if raw_token:
        return True, cipher.encrypt(raw_token)
    return False, None


class LoginForm(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)


class ActiveBotForm(BaseModel):
    bot_id: PositiveId


class ChangePasswordForm(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=256)
    new_password: SecretStr = Field(min_length=8, max_length=256)


class SessionUserView(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    tenant_id: int | None
    telegram_user_id: int | None


class BotSummaryView(BaseModel):
    id: int
    tenant_id: int
    name: str
    slug: str
    telegram_username: str | None
    status: str
    has_token: bool
    is_verified: bool
    setup_completed_steps: int = 0
    setup_total_steps: int = 5


class AdminSessionView(BaseModel):
    user: SessionUserView
    active_bot_id: int | None
    bots: list[BotSummaryView]


class BotCreateForm(BaseModel):
    name: str
    slug: str
    bot_token: SecretStr | None = None
    owner_telegram_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)
    status: Literal["draft", "active", "paused"] = "draft"
    tenant_id: PositiveId | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        return _validate_slug(value)


class BotUpdateForm(BaseModel):
    name: str
    owner_telegram_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)
    status: Literal["draft", "active", "paused"]
    bot_token: SecretStr | None = None
    clear_token: StrictBool = False

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)


class BotVerifyTokenForm(BaseModel):
    bot_token: SecretStr | None = None


class RuntimeSyncView(BaseModel):
    bot_id: int
    status: str
    commands_synced: bool
    webhook_configured: bool
    webhook_deleted: bool


class BotView(BaseModel):
    id: int
    tenant_id: int
    tenant_name: str
    tenant_slug: str
    name: str
    slug: str
    has_token: bool
    token_masked: str | None
    telegram_bot_id: int | None
    telegram_username: str | None
    owner_telegram_id: int | None
    status: str
    enabled_modules: list[str]
    category_count: int
    product_count: int


class BotSetupStepView(BaseModel):
    key: str
    required: bool
    completed: bool


class BotSetupProgressView(BaseModel):
    steps: list[BotSetupStepView]
    completed_steps: int
    total_steps: int
    required_completed: int
    required_total: int
    can_activate: bool
    is_active: bool


SupplierProviderType = Literal["auto", "canboso_v2", "internal_source_v1", "generic_rest"]


class CategoryGroupingRuleView(BaseModel):
    id: str
    category_name_vi: str
    category_name_en: str
    keywords: list[str]
    product_types: list[str]


class CategoryGroupingConfigView(BaseModel):
    fallback_category_vi: str
    fallback_category_en: str
    rules: list[CategoryGroupingRuleView]


class CategoryGroupingRuleForm(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    category_name_vi: str = Field(min_length=1, max_length=120)
    category_name_en: str = Field(min_length=1, max_length=120)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    product_types: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _validate_nonempty_name(value, max_len=64)

    @field_validator("category_name_vi", "category_name_en")
    @classmethod
    def validate_category_name(cls, value: str) -> str:
        return _validate_nonempty_name(value, max_len=120)

    @field_validator("keywords")
    @classmethod
    def validate_keywords(cls, value: list[str]) -> list[str]:
        return [item.strip()[:120] for item in value if item.strip()]

    @field_validator("product_types")
    @classmethod
    def validate_product_types(cls, value: list[str]) -> list[str]:
        return [item.strip()[:32] for item in value if item.strip()]

    @model_validator(mode="after")
    def validate_criteria(self) -> "CategoryGroupingRuleForm":
        if not self.keywords and not self.product_types:
            raise ValueError("Rule must include at least one keyword or product_type")
        return self


class CategoryGroupingConfigForm(BaseModel):
    fallback_category_vi: str = Field(default="📦 Sản phẩm khác", min_length=1, max_length=120)
    fallback_category_en: str = Field(default="📦 Other Products", min_length=1, max_length=120)
    rules: list[CategoryGroupingRuleForm] = Field(default_factory=list, max_length=120)

    @field_validator("fallback_category_vi", "fallback_category_en")
    @classmethod
    def validate_fallback_name(cls, value: str) -> str:
        return _validate_nonempty_name(value, max_len=120)


class GroupingBucketView(BaseModel):
    category_name_vi: str
    category_name_en: str
    matched_count: int
    is_fallback: bool
    sample_products: list[str]


class GroupingPreviewView(BaseModel):
    total_products: int
    locked_count: int
    unmatched_count: int
    buckets: list[GroupingBucketView]


class SupplierSourceView(BaseModel):
    id: int
    bot_id: int
    name: str
    provider_type: str
    api_url: str
    api_key_masked: str
    status: str
    balance_vnd: int
    catalog_count: int
    last_synced_at: str | None
    category_rules: CategoryGroupingConfigView | None = None


class GroupingApplyView(BaseModel):
    source: SupplierSourceView
    moved_count: int
    locked_count: int
    categories_created: int
    buckets: list[GroupingBucketView]


class SupplierSyncResultView(BaseModel):
    source: SupplierSourceView
    created: int
    updated: int
    out_of_stock: int
    total_remote: int
    balance_vnd: int
    restock_count: int
    notifications_sent: int


class SupplierSourceCreateForm(BaseModel):
    name: str
    provider_type: SupplierProviderType = "auto"
    api_url: str
    api_key: SecretStr = Field(min_length=1, max_length=512)
    status: Literal["connected", "paused", "error", "disabled"] = "connected"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)


class SupplierSourceUpdateForm(BaseModel):
    name: str
    provider_type: SupplierProviderType = "auto"
    api_url: str
    api_key: SecretStr | None = Field(default=None, max_length=512)
    status: Literal["connected", "paused", "error", "disabled"] = "connected"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)


class BotSettingsView(BaseModel):
    shop_name: str
    tagline: str
    banner_data_url: str | None
    banner_file_name: str | None
    telegram_support: str
    zalo_support: str
    custom_support_message: str
    channel_link: str
    topic_id: str
    chat_id_or_username: str
    markup_percent: int | None
    base_currency: str
    sync_source_notifications: bool
    auto_sync_catalog: bool
    catalog_category_rows: int
    catalog_category_columns: int
    category_colors: CategoryColors
    show_out_of_stock_products: bool
    require_channel_join: bool
    restock_notifications: bool
    broadcast_mirroring: bool
    owner_order_alerts: bool
    show_api_key_button: bool
    completion_templates: dict[str, dict[str, str]]


class BotConfigUpdateForm(BaseModel):
    bot_token: SecretStr | None = None
    clear_token: StrictBool = False
    owner_telegram_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)
    shop_name: str = Field(default="", max_length=120)
    tagline: str = Field(default="", max_length=2000)
    banner_data_url: str | None = None
    banner_file_name: str | None = Field(default=None, max_length=255)
    telegram_support: str = Field(default="", max_length=120)
    zalo_support: str = Field(default="", max_length=120)
    custom_support_message: str = Field(default="", max_length=2000)
    channel_link: str = Field(default="", max_length=255)
    topic_id: str = Field(default="", max_length=32)
    chat_id_or_username: str = Field(default="", max_length=120)
    markup_percent: StrictInt | None = Field(default=None, ge=0, le=1000)
    base_currency: str = Field(default="locale_default", max_length=24)
    sync_source_notifications: StrictBool = True
    auto_sync_catalog: StrictBool = True
    catalog_category_rows: StrictInt = Field(default=4, ge=1, le=100)
    category_colors: CategoryColors | None = None
    catalog_category_columns: StrictInt = Field(default=2, ge=1, le=10)
    show_out_of_stock_products: StrictBool | None = None
    require_channel_join: StrictBool = False
    restock_notifications: StrictBool = False
    broadcast_mirroring: StrictBool = False
    owner_order_alerts: StrictBool = True
    show_api_key_button: StrictBool = True
    completion_templates: dict[str, dict[str, str]] | None = None

    @model_validator(mode="after")
    def validate_category_grid(self) -> "BotConfigUpdateForm":
        if self.catalog_category_rows * self.catalog_category_columns > 100:
            raise ValueError("Category grid cannot show more than 100 buttons per page")
        return self


class BotConfigView(BaseModel):
    bot_id: int
    name: str
    slug: str
    status: str
    has_token: bool
    token_masked: str | None
    is_verified: bool
    telegram_bot_id: int | None
    telegram_username: str | None
    owner_telegram_id: int | None
    settings: BotSettingsView
    sources: list[SupplierSourceView]
    setup: BotSetupProgressView


class PlatformUserView(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    tenant_id: int | None
    telegram_user_id: int | None
    is_active: bool


class TenantView(BaseModel):
    id: int
    slug: str
    name: str
    status: str
    max_bots: int
    bot_count: int
    users: list[PlatformUserView]


class TenantCreateForm(BaseModel):
    name: str
    slug: str
    max_bots: StrictInt = Field(default=1, ge=1, le=100)
    owner_display_name: str
    owner_email: str
    owner_password: SecretStr = Field(min_length=8, max_length=256)
    owner_telegram_user_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)

    @field_validator("name", "owner_display_name")
    @classmethod
    def validate_names(cls, value: str) -> str:
        return _validate_nonempty_name(value)

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        return _validate_slug(value)

    @field_validator("owner_email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_email(value)


class TenantUpdateForm(BaseModel):
    name: str
    max_bots: StrictInt = Field(ge=1, le=100)
    status: Literal["active", "suspended"]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)


class TenantUserCreateForm(BaseModel):
    email: str
    display_name: str
    password: SecretStr = Field(min_length=8, max_length=256)
    telegram_user_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_nonempty_name(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_email(value)


class TenantUserUpdateForm(BaseModel):
    display_name: str | None = None
    is_active: StrictBool | None = None
    new_password: SecretStr | None = Field(default=None, min_length=8, max_length=256)
    telegram_user_id: StrictInt | None = Field(default=None, ge=1, le=2**63 - 1)
    update_telegram_user_id: StrictBool = False

    @field_validator("display_name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_nonempty_name(value)


class CategoryForm(BaseModel):
    name_vi: str
    name_en: str
    sort_order: StrictInt = Field(default=0, ge=0, le=2**31 - 1)

    @field_validator("name_vi", "name_en")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return category_name(value)


class CategoryOrder(BaseModel):
    sort_order: StrictInt = Field(ge=0, le=2**31 - 1)


class VisibilityForm(BaseModel):
    is_visible: StrictBool


class CategoryIdsForm(BaseModel):
    category_ids: list[PositiveId] = Field(min_length=1, max_length=100)

    @field_validator("category_ids")
    @classmethod
    def validate_unique_ids(cls, value: list[int]) -> list[int]:
        return _unique_positive_ids(value)


class CategoryBulkVisibility(CategoryIdsForm):
    is_visible: StrictBool


class CategoryView(CategoryForm):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_visible: bool
    product_count: int = 0


class CategoryOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name_vi: str
    name_en: str
    is_visible: bool


class StatusCounts(BaseModel):
    all: int
    published: int
    hidden: int


class CategoryPage(BaseModel):
    items: list[CategoryView]
    total: int
    has_more: bool
    counts: StatusCounts


class ProductIdsForm(BaseModel):
    product_ids: list[PositiveId] = Field(min_length=1, max_length=100)

    @field_validator("product_ids")
    @classmethod
    def validate_unique_ids(cls, value: list[int]) -> list[int]:
        return _unique_positive_ids(value)


class ProductBulkVisibility(ProductIdsForm):
    is_visible: StrictBool


class ProductForm(BaseModel):
    category_id: PositiveId
    name_vi: str
    name_en: str
    description_vi: str = ""
    description_en: str = ""
    price_vnd: StrictInt = Field(ge=0, le=2**63 - 1)
    sort_order: StrictInt = Field(default=0, ge=0, le=2**31 - 1)
    pricing_mode: Literal["manual", "markup"] | None = None
    stock_quantity: StrictInt | None = Field(default=None, ge=0, le=2**31 - 1)
    fulfillment_mode: Literal["manual", "inventory", "unconfigured", "supplier"] | None = None
    unit_cost_vnd: StrictInt | None = Field(default=None, ge=0, le=2**63 - 1)

    @field_validator("name_vi", "name_en")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return product_name(value)

    @field_validator("description_vi", "description_en")
    @classmethod
    def validate_description(cls, value: str) -> str:
        return product_description(value)


class ProductView(ProductForm):
    id: int
    is_visible: bool
    category_name_en: str
    category_name_vi: str
    category_is_visible: bool
    pricing_mode: Literal["manual", "markup"] = "manual"
    fulfillment_mode: Literal["manual", "inventory", "unconfigured", "supplier"] = "unconfigured"
    unit_cost_vnd: int | None = None
    source_id: int | None = None
    source_name: str | None = None
    external_product_id: str | None = None
    external_product_type: str | None = None
    source_price_vnd: int | None = None
    category_locked: bool = False
    last_synced_at: str | None = None


class ProductPage(BaseModel):
    items: list[ProductView]
    total: int
    has_more: bool
    counts: StatusCounts


def get_auth(request: Request) -> AdminAuth:
    return request.app.state.admin_auth


def get_catalog(request: Request) -> CatalogRepository:
    return request.app.state.catalog


def get_platform(request: Request) -> PlatformRepository:
    return request.app.state.platform


def get_bot_config(request: Request) -> BotConfigRepository:
    return request.app.state.bot_config


def get_sessions_repo(request: Request) -> AdminSessionRepository:
    return request.app.state.sessions_repo


def get_cipher(request: Request) -> SecretCipher:
    return request.app.state.cipher


def get_token_verifier(request: Request) -> TokenVerifier:
    return request.app.state.token_verifier


def get_bot_runtime(request: Request) -> BotRuntimeManager:
    return request.app.state.bot_runtime


def get_supplier_sync(request: Request) -> SupplierSyncService:
    return request.app.state.supplier_sync


async def _best_effort_runtime_sync(
    bot_runtime: BotRuntimeManager,
    bot_id: int,
    *,
    tenant_id: int | None,
    reason: str,
) -> None:
    try:
        await bot_runtime.sync_bot_runtime(bot_id, tenant_id=tenant_id)
    except Exception as error:
        logger.warning(
            "Best-effort runtime sync failed after %s for bot %s (%s).",
            reason,
            bot_id,
            type(error).__name__,
        )


async def require_session(
    request: Request, auth: Annotated[AdminAuth, Depends(get_auth)]
) -> SessionAuthRow:
    return await auth.require_session(request.cookies.get(COOKIE_NAME))


async def require_super_admin(
    session: Annotated[SessionAuthRow, Depends(require_session)],
) -> SessionAuthRow:
    if session.role != "super_admin":
        raise HTTPException(403, detail="forbidden")
    return session


def _tenant_scope(session: SessionAuthRow) -> int | None:
    if session.role == "super_admin":
        return None
    if session.tenant_id is None:
        raise HTTPException(403, detail="forbidden")
    return session.tenant_id


async def resolve_active_bot(
    request: Request,
    session: Annotated[SessionAuthRow, Depends(require_session)],
    platform: Annotated[PlatformRepository, Depends(get_platform)],
) -> BotInstance:
    scope_tenant_id = _tenant_scope(session)
    raw_header = request.headers.get("X-Bot-Id")
    if raw_header is not None and raw_header.strip():
        raw_value = raw_header.strip()
        if not (len(raw_value) <= 19 and raw_value.isascii() and raw_value.isdecimal()):
            raise HTTPException(400, detail="invalid_bot_id")
        requested_bot_id = int(raw_value)
        if not (1 <= requested_bot_id <= 2**63 - 1):
            raise HTTPException(400, detail="invalid_bot_id")
    else:
        requested_bot_id = session.active_bot_id

    if requested_bot_id is None:
        requested_bot_id = await platform.get_first_bot_id(tenant_id=scope_tenant_id)
        if requested_bot_id is None:
            raise HTTPException(400, detail="bot_required")

    bot = await platform.get_bot(requested_bot_id, tenant_id=scope_tenant_id)
    if bot is None:
        raise HTTPException(404, detail="bot_not_found")
    return bot


Auth = Annotated[AdminAuth, Depends(get_auth)]
Session = Annotated[SessionAuthRow, Depends(require_session)]
SuperAdmin = Annotated[SessionAuthRow, Depends(require_super_admin)]
ActiveBot = Annotated[BotInstance, Depends(resolve_active_bot)]
Catalog = Annotated[CatalogRepository, Depends(get_catalog)]
Platform = Annotated[PlatformRepository, Depends(get_platform)]
BotConfig = Annotated[BotConfigRepository, Depends(get_bot_config)]
SessionsRepo = Annotated[AdminSessionRepository, Depends(get_sessions_repo)]
Cipher = Annotated[SecretCipher, Depends(get_cipher)]
Verifier = Annotated[TokenVerifier, Depends(get_token_verifier)]
BotRuntime = Annotated[BotRuntimeManager, Depends(get_bot_runtime)]
SupplierSync = Annotated[SupplierSyncService, Depends(get_supplier_sync)]


def _user_view(user: PlatformUser) -> PlatformUserView:
    return PlatformUserView(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        tenant_id=user.tenant_id,
        telegram_user_id=user.telegram_user_id,
        is_active=user.is_active,
    )


def _tenant_view(details: TenantWithDetails) -> TenantView:
    return TenantView(
        id=details.tenant.id,
        slug=details.tenant.slug,
        name=details.tenant.name,
        status=details.tenant.status,
        max_bots=details.tenant.max_bots,
        bot_count=details.bot_count,
        users=[_user_view(user) for user in details.users],
    )


def _bot_summary(bot: BotInstance, setup: BotSetupProgress | None = None) -> BotSummaryView:
    return BotSummaryView(
        id=bot.id,
        tenant_id=bot.tenant_id,
        name=bot.name,
        slug=bot.slug,
        telegram_username=bot.telegram_username,
        status=bot.status,
        has_token=bool(bot.bot_token_encrypted),
        is_verified=bot.telegram_bot_id is not None,
        setup_completed_steps=setup.completed_steps if setup is not None else 0,
        setup_total_steps=setup.total_steps if setup is not None else 5,
    )


def _mask_encrypted_secret(encrypted: str | None, cipher: SecretCipher) -> str | None:
    if not encrypted:
        return None
    try:
        return mask_secret(cipher.decrypt(encrypted))
    except ValueError:
        return "***"


def _bot_view(row: BotWithCounts, cipher: SecretCipher) -> BotView:
    bot = row.bot
    return BotView(
        id=bot.id,
        tenant_id=bot.tenant_id,
        tenant_name=row.tenant_name,
        tenant_slug=row.tenant_slug,
        name=bot.name,
        slug=bot.slug,
        has_token=bool(bot.bot_token_encrypted),
        token_masked=_mask_encrypted_secret(bot.bot_token_encrypted, cipher),
        telegram_bot_id=bot.telegram_bot_id,
        telegram_username=bot.telegram_username,
        owner_telegram_id=bot.owner_telegram_id,
        status=bot.status,
        enabled_modules=list(bot.enabled_modules),
        category_count=row.category_count,
        product_count=row.product_count,
    )


def _grouping_config_view(config: CategoryGroupingConfig) -> CategoryGroupingConfigView:
    return CategoryGroupingConfigView(
        fallback_category_vi=config.fallback_category_vi,
        fallback_category_en=config.fallback_category_en,
        rules=[
            CategoryGroupingRuleView(
                id=rule.id,
                category_name_vi=rule.category_name_vi,
                category_name_en=rule.category_name_en,
                keywords=list(rule.keywords),
                product_types=list(rule.product_types),
            )
            for rule in config.rules
        ],
    )


def _form_to_grouping_config(form: CategoryGroupingConfigForm) -> CategoryGroupingConfig:
    return CategoryGroupingConfig(
        fallback_category_vi=form.fallback_category_vi,
        fallback_category_en=form.fallback_category_en,
        rules=tuple(
            CategoryGroupingRule(
                id=rule.id,
                category_name_vi=rule.category_name_vi,
                category_name_en=rule.category_name_en,
                keywords=tuple(rule.keywords),
                product_types=tuple(rule.product_types),
            )
            for rule in form.rules
        ),
    )


def _grouping_bucket_views(buckets: list[GroupingBucketSummary]) -> list[GroupingBucketView]:
    return [
        GroupingBucketView(
            category_name_vi=bucket.category_name_vi,
            category_name_en=bucket.category_name_en,
            matched_count=bucket.matched_count,
            is_fallback=bucket.is_fallback,
            sample_products=list(bucket.sample_products),
        )
        for bucket in buckets
    ]


def _supplier_source_view(source: SupplierSource, cipher: SecretCipher) -> SupplierSourceView:
    parsed_rules = parse_grouping_config(source.category_rules)
    return SupplierSourceView(
        id=source.id,
        bot_id=source.bot_id,
        name=source.name,
        provider_type=source.provider_type,
        api_url=source.api_url,
        api_key_masked=_mask_encrypted_secret(source.api_key_encrypted, cipher) or "***",
        status=source.status,
        balance_vnd=source.balance_vnd,
        catalog_count=source.catalog_count,
        last_synced_at=(
            source.last_synced_at.isoformat() if source.last_synced_at is not None else None
        ),
        category_rules=_grouping_config_view(parsed_rules) if parsed_rules is not None else None,
    )


def _bot_config_view(snapshot: BotConfigSnapshot, cipher: SecretCipher) -> BotConfigView:
    bot = snapshot.bot
    cfg = snapshot.settings
    return BotConfigView(
        bot_id=bot.id,
        name=bot.name,
        slug=bot.slug,
        status=bot.status,
        has_token=bool(bot.bot_token_encrypted),
        token_masked=_mask_encrypted_secret(bot.bot_token_encrypted, cipher),
        is_verified=bot.telegram_bot_id is not None,
        telegram_bot_id=bot.telegram_bot_id,
        telegram_username=bot.telegram_username,
        owner_telegram_id=bot.owner_telegram_id,
        settings=BotSettingsView(
            shop_name=cfg.shop_name,
            tagline=cfg.tagline,
            banner_data_url=cfg.banner_data_url,
            banner_file_name=cfg.banner_file_name,
            telegram_support=cfg.telegram_support,
            zalo_support=cfg.zalo_support,
            custom_support_message=cfg.custom_support_message,
            channel_link=cfg.channel_link,
            topic_id=cfg.topic_id,
            chat_id_or_username=cfg.chat_id_or_username,
            markup_percent=cfg.markup_percent,
            base_currency=cfg.base_currency,
            sync_source_notifications=cfg.sync_source_notifications,
            auto_sync_catalog=cfg.auto_sync_catalog,
            catalog_category_rows=cfg.catalog_category_rows,
            catalog_category_columns=cfg.catalog_category_columns,
            category_colors=cfg.category_colors,
            show_out_of_stock_products=cfg.show_out_of_stock_products,
            require_channel_join=cfg.require_channel_join,
            restock_notifications=cfg.restock_notifications,
            broadcast_mirroring=cfg.broadcast_mirroring,
            owner_order_alerts=cfg.owner_order_alerts,
            show_api_key_button=cfg.show_api_key_button,
            completion_templates=cfg.completion_templates,
        ),
        sources=[_supplier_source_view(source, cipher) for source in snapshot.sources],
        setup=BotSetupProgressView(
            steps=[
                BotSetupStepView(key=step.key, required=step.required, completed=step.completed)
                for step in snapshot.setup.steps
            ],
            completed_steps=snapshot.setup.completed_steps,
            total_steps=snapshot.setup.total_steps,
            required_completed=snapshot.setup.required_completed,
            required_total=snapshot.setup.required_total,
            can_activate=snapshot.setup.can_activate,
            is_active=snapshot.setup.is_active,
        ),
    )


def _category_view(category: CatalogCategory, product_count: int) -> CategoryView:
    return CategoryView(
        id=category.id,
        name_vi=category.name_vi,
        name_en=category.name_en,
        sort_order=category.sort_order,
        is_visible=category.is_visible,
        product_count=product_count,
    )


def _product_view(row: ProductAdminRow) -> ProductView:
    product = row.product
    pricing_mode: Literal["manual", "markup"] = (
        "markup" if product.pricing_mode == "markup" else "manual"
    )
    fulfillment_mode: Literal["manual", "inventory", "unconfigured", "supplier"] = (
        product.fulfillment_mode
        if product.fulfillment_mode in {"manual", "inventory", "unconfigured", "supplier"}
        else "unconfigured"
    )
    return ProductView(
        id=product.id,
        category_id=product.category_id,
        name_vi=product.name_vi,
        name_en=product.name_en,
        description_vi=product.description_vi,
        description_en=product.description_en,
        price_vnd=product.price_vnd,
        sort_order=product.sort_order,
        is_visible=product.is_visible,
        category_name_en=row.category_name_en,
        category_name_vi=row.category_name_vi,
        category_is_visible=row.category_is_visible,
        pricing_mode=pricing_mode,
        fulfillment_mode=fulfillment_mode,
        unit_cost_vnd=product.unit_cost_vnd,
        stock_quantity=product.stock_quantity,
        source_id=product.source_id,
        source_name=row.source_name,
        external_product_id=product.external_product_id,
        external_product_type=product.external_product_type,
        source_price_vnd=product.source_price_vnd,
        category_locked=bool(product.category_locked),
        last_synced_at=(
            product.last_synced_at.isoformat() if product.last_synced_at is not None else None
        ),
    )


def _raise_supplier_http_error(exc: SupplierError) -> NoReturn:
    if isinstance(exc, (SupplierAuthError, SupplierUnsupportedError)) or exc.status_code == 400:
        raise HTTPException(400, detail=exc.code) from None
    if isinstance(exc, SupplierRateLimitError):
        raise HTTPException(
            429,
            detail=exc.code,
            headers={"Retry-After": str(exc.retry_after or 12)},
        ) from None
    if isinstance(exc, SupplierNetworkError):
        raise HTTPException(502, detail=exc.code) from None
    raise HTTPException(502, detail=exc.code) from None


async def save_category(
    catalog: CatalogRepository, session: SessionAuthRow, change: CategoryChange
) -> CategoryView:
    category_id = await catalog.save_category(
        change,
        actor_telegram_id=session.telegram_user_id,
        actor_user_id=session.user_id,
    )
    row = (
        await catalog.get_admin_category_with_count(category_id)
        if category_id is not None
        else None
    )
    if row is None:
        raise HTTPException(404, detail="category_not_found")
    category, product_count = row
    return _category_view(category, product_count)


async def save_product(
    catalog: CatalogRepository, session: SessionAuthRow, change: ProductChange
) -> ProductView:
    status, product_id = await catalog.save_product(
        change,
        actor_telegram_id=session.telegram_user_id,
        actor_user_id=session.user_id,
    )
    if status == ProductSaveStatus.CATEGORY_NOT_FOUND:
        raise HTTPException(404, detail="category_not_found")
    if status == ProductSaveStatus.FULFILLMENT_LOCKED:
        raise HTTPException(409, detail="product_fulfillment_locked")
    if status == ProductSaveStatus.INVALID_FULFILLMENT_MODE:
        raise HTTPException(422, detail="invalid_fulfillment_mode")
    if status == ProductSaveStatus.NOT_FOUND or product_id is None:
        raise HTTPException(404, detail="product_not_found")
    row = await catalog.get_admin_product(product_id)
    if row is None:
        raise HTTPException(404, detail="product_not_found")
    return _product_view(row)


def create_app(
    settings: AdminSettings,
    database_url: URL,
    *,
    token_verifier: TokenVerifier | None = None,
    bot_factory: Callable[[str], Bot] | None = None,
    webhook_base_url: str | None = None,
    supplier_adapter_factory: SupplierAdapterFactory | None = None,
    enable_store_worker: bool = False,
) -> FastAPI:
    verifier = token_verifier or default_token_verifier
    resolved_webhook_url = (
        (webhook_base_url.strip().rstrip("/") or None)
        if webhook_base_url is not None
        else load_webhook_base_url()
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with database_engine(database_url) as engine:
            await upgrade_database(engine)
            sessions = async_sessionmaker(engine)
            platform = PlatformRepository(sessions)
            await platform.ensure_bootstrap_super_admin(
                email=settings.email,
                password_hash=settings.password_hash,
                owner_telegram_id=settings.owner_id,
            )
            sessions_repo = AdminSessionRepository(sessions)
            app.state.sessions = sessions
            app.state.platform = platform
            app.state.sessions_repo = sessions_repo
            app.state.cipher = SecretCipher(settings.encryption_key)
            app.state.inventory_hmac_key = derive_inventory_hmac_key(settings.encryption_key)
            app.state.admin_auth = AdminAuth(platform, sessions_repo, settings.encryption_key)
            app.state.catalog = CatalogRepository(sessions)
            app.state.bot_config = BotConfigRepository(sessions)
            app.state.bot_menus = BotMenuRepository(sessions)
            app.state.supplier_sync = SupplierSyncService(
                sessions,
                app.state.cipher,
                adapter_factory=supplier_adapter_factory or default_supplier_adapter_factory,
            )
            app.state.token_verifier = verifier
            bot_runtime = BotRuntimeManager(
                sessions,
                app.state.cipher,
                webhook_base_url=resolved_webhook_url,
                bot_factory=bot_factory or Bot,
            )
            app.state.bot_runtime = bot_runtime
            store_worker = StoreJobWorker(sessions)
            app.state.store_worker = store_worker
            menu_retry = None
            if bot_runtime.webhook_base_url:
                menu_retry = asyncio.create_task(
                    bot_runtime.run_menu_reconciliation(), name="resellerbot-menu-sync"
                )
            if enable_store_worker:
                register_store_job_handlers(
                    store_worker,
                    sessions,
                    app.state.cipher,
                    telegram_sender=RuntimeTelegramSender(
                        runtime_manager=bot_runtime,
                        session_factory=sessions,
                    ),
                    supplier_adapter_factory=supplier_adapter_factory,
                )
                store_worker.start()
            try:
                yield
            finally:
                await store_worker.stop()
                if menu_retry is not None:
                    menu_retry.cancel()
                    with suppress(asyncio.CancelledError):
                        await menu_retry
                await bot_runtime.close()

    app = FastAPI(
        title="ResellerBot Studio Admin API",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    install_menu_routes(app, PREFIX, resolve_active_bot)
    install_banking_routes(
        app,
        PREFIX,
        resolve_active_bot,
        public_webhook_base_url=resolved_webhook_url,
        resolve_session=require_session,
    )
    install_store_routes(app, PREFIX, resolve_active_bot, resolve_session=require_session)
    install_wallet_routes(app, PREFIX, resolve_active_bot, resolve_session=require_session)
    install_order_routes(app, PREFIX, resolve_active_bot, resolve_session=require_session)
    install_inventory_routes(app, PREFIX, resolve_active_bot, resolve_session=require_session)

    @app.middleware("http")
    async def protect_writes(request: Request, call_next) -> Response:
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and not request.url.path.startswith("/webhooks/telegram/")
            and not request.url.path.startswith("/webhooks/bank/sepay/")
            and request.headers.get("origin") not in settings.allowed_origins
        ):
            return JSONResponse(
                {"detail": "origin_not_allowed"}, 403, headers={"Cache-Control": "no-store"}
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "invalid_input"}, 422, headers={"Cache-Control": "no-store"})

    @app.post("/webhooks/telegram/{bot_id}")
    async def telegram_webhook(
        bot_id: BotId,
        request: Request,
        bot_runtime: BotRuntime,
    ) -> dict[str, bool]:
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(400, detail="invalid_update") from None
        if not isinstance(payload, dict):
            raise HTTPException(400, detail="invalid_update")

        secret_header = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        status = await bot_runtime.process_webhook_update(bot_id, secret_header, payload)
        if status == WebhookDispatchStatus.NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if status == WebhookDispatchStatus.FORBIDDEN:
            raise HTTPException(403, detail="forbidden")
        if status == WebhookDispatchStatus.INVALID_TOKEN:
            raise HTTPException(503, detail="bot_token_unavailable")
        return {"ok": True}

    @app.post(f"{PREFIX}/session", status_code=204)
    async def sign_in(form: LoginForm, request: Request, auth: Auth) -> Response:
        token = await auth.login(
            form.email,
            form.password.get_secret_value(),
            request.cookies.get(COOKIE_NAME),
            request.client.host if request.client is not None else None,
        )
        response = Response(status_code=204)
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=SESSION_TTL,
            httponly=True,
            samesite="lax",
            secure=settings.secure_cookie,
        )
        return response

    @app.get(f"{PREFIX}/session", response_model=AdminSessionView)
    async def session_status(
        session: Session, platform: Platform, bot_config: BotConfig
    ) -> AdminSessionView:
        scope_tenant_id = _tenant_scope(session)
        bot_rows = await platform.list_bots_with_counts(tenant_id=scope_tenant_id)
        progress_map = await bot_config.get_setup_progress_map([row.bot for row in bot_rows])
        bots = [_bot_summary(row.bot, progress_map.get(row.bot.id)) for row in bot_rows]
        bot_ids = {bot.id for bot in bots}
        active_bot_id = session.active_bot_id if session.active_bot_id in bot_ids else None
        if active_bot_id is None and bots:
            active_bot_id = bots[0].id
        return AdminSessionView(
            user=SessionUserView(
                id=session.user_id,
                email=session.email,
                display_name=session.display_name,
                role=session.role,
                tenant_id=session.tenant_id,
                telegram_user_id=session.telegram_user_id,
            ),
            active_bot_id=active_bot_id,
            bots=bots,
        )

    @app.put(f"{PREFIX}/session/active-bot", status_code=204)
    async def switch_active_bot(
        form: ActiveBotForm, session: Session, auth: Auth, platform: Platform
    ) -> Response:
        bot = await platform.get_bot(form.bot_id, tenant_id=_tenant_scope(session))
        if bot is None:
            raise HTTPException(404, detail="bot_not_found")
        await auth.set_active_bot(session, bot.id)
        return Response(status_code=204)

    @app.put(f"{PREFIX}/session/password", status_code=204)
    async def update_own_password(
        form: ChangePasswordForm, session: Session, auth: Auth
    ) -> Response:
        await auth.change_password(
            session,
            form.current_password.get_secret_value(),
            form.new_password.get_secret_value(),
        )
        return Response(status_code=204)

    @app.delete(f"{PREFIX}/session", status_code=204)
    async def sign_out(request: Request, auth: Auth) -> Response:
        await auth.logout(request.cookies.get(COOKIE_NAME))
        response = Response(status_code=204)
        response.delete_cookie(
            COOKIE_NAME, httponly=True, samesite="lax", secure=settings.secure_cookie
        )
        return response

    # Bot Management Endpoints
    @app.get(f"{PREFIX}/bots")
    async def list_bots(
        session: Session,
        platform: Platform,
        cipher: Cipher,
        tenant_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    ) -> list[BotView]:
        scope_tenant_id = _tenant_scope(session)
        filter_tenant_id = tenant_id if scope_tenant_id is None else scope_tenant_id
        rows = await platform.list_bots_with_counts(tenant_id=filter_tenant_id)
        return [_bot_view(row, cipher) for row in rows]

    @app.post(f"{PREFIX}/bots", status_code=201)
    async def create_bot(
        form: BotCreateForm,
        session: Session,
        platform: Platform,
        cipher: Cipher,
        bot_runtime: BotRuntime,
    ) -> BotView:
        if session.role == "super_admin":
            target_tenant_id = form.tenant_id or 1
        else:
            if session.tenant_id is None or (
                form.tenant_id is not None and form.tenant_id != session.tenant_id
            ):
                raise HTTPException(403, detail="forbidden")
            target_tenant_id = session.tenant_id

        raw_token = form.bot_token.get_secret_value().strip() if form.bot_token else ""
        encrypted_token = cipher.encrypt(raw_token) if raw_token else None
        status, created = await platform.create_bot(
            target_tenant_id,
            name=form.name,
            slug=form.slug,
            bot_token_encrypted=encrypted_token,
            owner_telegram_id=form.owner_telegram_id,
            status=form.status,
            webhook_secret=token_urlsafe(24),
        )
        if status == BotCreateStatus.TENANT_NOT_FOUND:
            raise HTTPException(404, detail="tenant_not_found")
        if status == BotCreateStatus.TENANT_SUSPENDED:
            raise HTTPException(403, detail="account_disabled")
        if status == BotCreateStatus.QUOTA_EXCEEDED:
            raise HTTPException(409, detail="quota_exceeded")
        if status == BotCreateStatus.SLUG_EXISTS or created is None:
            raise HTTPException(409, detail="slug_exists")
        if created.bot.status == "active" and bot_runtime.webhook_base_url:
            await _best_effort_runtime_sync(
                bot_runtime,
                created.bot.id,
                tenant_id=target_tenant_id,
                reason="creating active bot",
            )
        return _bot_view(created, cipher)

    @app.put(f"{PREFIX}/bots/{{bot_id}}")
    async def update_bot(
        bot_id: BotId,
        form: BotUpdateForm,
        session: Session,
        platform: Platform,
        cipher: Cipher,
        bot_runtime: BotRuntime,
    ) -> BotView:
        scope_tenant_id = _tenant_scope(session)
        update_token, encrypted_token = _resolve_token_update(
            form.bot_token, form.clear_token, cipher
        )
        if update_token:
            await bot_runtime.retire_bot_webhook(bot_id, tenant_id=scope_tenant_id)

        updated = await platform.update_bot(
            bot_id,
            tenant_id=scope_tenant_id,
            name=form.name,
            owner_telegram_id=form.owner_telegram_id,
            status=form.status,
            bot_token_encrypted=encrypted_token,
            update_token=update_token,
        )
        if updated is None:
            raise HTTPException(404, detail="bot_not_found")
        if bot_runtime.webhook_base_url:
            await _best_effort_runtime_sync(
                bot_runtime, bot_id, tenant_id=scope_tenant_id, reason="updating bot"
            )
        elif form.status in {"paused", "draft"} or update_token:
            await bot_runtime.close_bot(bot_id)
        return _bot_view(updated, cipher)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/verify-token")
    async def verify_bot_token(
        bot_id: BotId,
        session: Session,
        platform: Platform,
        cipher: Cipher,
        token_verifier_fn: Verifier,
        bot_runtime: BotRuntime,
        form: BotVerifyTokenForm | None = Body(default=None),
    ) -> BotView:
        scope_tenant_id = _tenant_scope(session)
        bot = await platform.get_bot(bot_id, tenant_id=scope_tenant_id)
        if bot is None:
            raise HTTPException(404, detail="bot_not_found")
        expected_bot_token_encrypted = bot.bot_token_encrypted

        override_token = (
            form.bot_token.get_secret_value().strip() if form and form.bot_token else ""
        )
        if override_token:
            plain_token = override_token
            encrypted_override: str | None = cipher.encrypt(override_token)
        elif bot.bot_token_encrypted:
            try:
                plain_token = cipher.decrypt(bot.bot_token_encrypted)
            except ValueError:
                raise HTTPException(400, detail="bot_token_unreadable") from None
            encrypted_override = None
        else:
            raise HTTPException(400, detail="bot_token_missing")

        identity = await token_verifier_fn(plain_token)
        if encrypted_override is not None:
            await bot_runtime.retire_bot_webhook(bot_id, tenant_id=scope_tenant_id)
        status, updated = await platform.save_bot_verification(
            bot_id,
            telegram_bot_id=identity.telegram_bot_id,
            telegram_username=identity.username,
            expected_bot_token_encrypted=expected_bot_token_encrypted,
            bot_token_encrypted=encrypted_override,
            tenant_id=scope_tenant_id,
        )
        if status == BotVerificationStatus.TELEGRAM_BOT_CONFLICT:
            raise HTTPException(409, detail="telegram_bot_already_connected")
        if status == BotVerificationStatus.TOKEN_CHANGED:
            raise HTTPException(409, detail="bot_token_changed")
        if status == BotVerificationStatus.NOT_FOUND or updated is None:
            raise HTTPException(404, detail="bot_not_found")
        if encrypted_override is not None:
            if bot_runtime.webhook_base_url:
                await _best_effort_runtime_sync(
                    bot_runtime,
                    bot_id,
                    tenant_id=scope_tenant_id,
                    reason="verifying bot token",
                )
            else:
                await bot_runtime.close_bot(bot_id)
        return _bot_view(updated, cipher)

    @app.delete(f"{PREFIX}/bots/{{bot_id}}", status_code=204)
    async def delete_bot(
        bot_id: BotId,
        session: Session,
        platform: Platform,
        bot_runtime: BotRuntime,
    ) -> Response:
        scope_tenant_id = _tenant_scope(session)
        if bot_id != 1:
            if await platform.bot_has_store_data(bot_id, tenant_id=scope_tenant_id):
                raise HTTPException(409, detail="bot_has_store_data")
            await bot_runtime.retire_bot_webhook(bot_id, tenant_id=scope_tenant_id)
        result = await platform.delete_bot(bot_id, tenant_id=scope_tenant_id)
        if result == BotDeleteStatus.NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == BotDeleteStatus.PROTECTED:
            raise HTTPException(409, detail="protected_bot")
        if result == BotDeleteStatus.HAS_STORE_DATA:
            raise HTTPException(409, detail="bot_has_store_data")
        await bot_runtime.close_bot(bot_id)
        return Response(status_code=204)

    # Bot Config & Supplier Source Endpoints
    @app.get(f"{PREFIX}/bots/{{bot_id}}/config")
    async def get_bot_config_endpoint(
        bot_id: BotId,
        session: Session,
        bot_config: BotConfig,
        cipher: Cipher,
    ) -> BotConfigView:
        snapshot = await bot_config.get_bot_config(bot_id, tenant_id=_tenant_scope(session))
        if snapshot is None:
            raise HTTPException(404, detail="bot_not_found")
        return _bot_config_view(snapshot, cipher)

    @app.put(f"{PREFIX}/bots/{{bot_id}}/config")
    async def update_bot_config_endpoint(
        bot_id: BotId,
        form: BotConfigUpdateForm,
        session: Session,
        bot_config: BotConfig,
        cipher: Cipher,
        bot_runtime: BotRuntime,
    ) -> BotConfigView:
        scope_tenant_id = _tenant_scope(session)
        banner_data_url = _validate_banner_data_url(form.banner_data_url)
        zalo_support = _validate_zalo_support(form.zalo_support)
        banner_file_name = (
            (form.banner_file_name.strip() or None)
            if banner_data_url is not None and form.banner_file_name is not None
            else None
        )
        update_token, encrypted_token = _resolve_token_update(
            form.bot_token, form.clear_token, cipher
        )
        if update_token:
            await bot_runtime.retire_bot_webhook(bot_id, tenant_id=scope_tenant_id)
        snapshot = await bot_config.save_bot_config(
            bot_id,
            tenant_id=scope_tenant_id,
            owner_telegram_id=form.owner_telegram_id,
            bot_token_encrypted=encrypted_token,
            update_token=update_token,
            shop_name=form.shop_name.strip(),
            tagline=form.tagline.strip(),
            banner_data_url=banner_data_url,
            banner_file_name=banner_file_name,
            telegram_support=form.telegram_support.strip(),
            zalo_support=zalo_support,
            custom_support_message=form.custom_support_message.strip(),
            channel_link=form.channel_link.strip(),
            topic_id=form.topic_id.strip(),
            chat_id_or_username=form.chat_id_or_username.strip(),
            markup_percent=form.markup_percent,
            base_currency=form.base_currency.strip() or "locale_default",
            sync_source_notifications=form.sync_source_notifications,
            auto_sync_catalog=form.auto_sync_catalog,
            catalog_category_rows=form.catalog_category_rows,
            catalog_category_columns=form.catalog_category_columns,
            category_colors=form.category_colors,
            show_out_of_stock_products=form.show_out_of_stock_products,
            require_channel_join=form.require_channel_join,
            restock_notifications=form.restock_notifications,
            broadcast_mirroring=form.broadcast_mirroring,
            owner_order_alerts=form.owner_order_alerts,
            show_api_key_button=form.show_api_key_button,
            completion_templates=form.completion_templates,
        )
        if snapshot is None:
            raise HTTPException(404, detail="bot_not_found")
        if bot_runtime.webhook_base_url and snapshot.bot.status == "active":
            await _best_effort_runtime_sync(
                bot_runtime,
                bot_id,
                tenant_id=scope_tenant_id,
                reason="saving bot config",
            )
        elif update_token:
            await bot_runtime.close_bot(bot_id)
        return _bot_config_view(snapshot, cipher)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/config/reset")
    async def reset_bot_config_endpoint(
        bot_id: BotId,
        session: Session,
        bot_config: BotConfig,
        cipher: Cipher,
        bot_runtime: BotRuntime,
    ) -> BotConfigView:
        scope_tenant_id = _tenant_scope(session)
        snapshot = await bot_config.reset_bot_settings(bot_id, tenant_id=scope_tenant_id)
        if snapshot is None:
            raise HTTPException(404, detail="bot_not_found")
        if bot_runtime.webhook_base_url and snapshot.bot.status == "active":
            await _best_effort_runtime_sync(
                bot_runtime,
                bot_id,
                tenant_id=scope_tenant_id,
                reason="resetting bot config",
            )
        return _bot_config_view(snapshot, cipher)

    @app.get(f"{PREFIX}/bots/{{bot_id}}/sources/grouping-preset")
    async def get_grouping_preset_endpoint(
        bot_id: BotId,
        session: Session,
        bot_config: BotConfig,
    ) -> CategoryGroupingConfigView:
        snapshot = await bot_config.get_bot_config(bot_id, tenant_id=_tenant_scope(session))
        if snapshot is None:
            raise HTTPException(404, detail="bot_not_found")
        return _grouping_config_view(DIGITAL_AI_GROUPING_PRESET)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/sources", status_code=201)
    async def create_supplier_source_endpoint(
        bot_id: BotId,
        form: SupplierSourceCreateForm,
        session: Session,
        bot_config: BotConfig,
        supplier_sync: SupplierSync,
        cipher: Cipher,
    ) -> SupplierSourceView:
        api_url = _validate_http_url(form.api_url)
        raw_api_key = form.api_key.get_secret_value().strip()
        if not raw_api_key:
            raise HTTPException(400, detail="invalid_api_key")
        scope_tenant_id = _tenant_scope(session)
        existing_bot = await bot_config.get_bot_config(bot_id, tenant_id=scope_tenant_id)
        if existing_bot is None:
            raise HTTPException(404, detail="bot_not_found")

        provider_type = form.provider_type
        balance_vnd = 0
        status = form.status
        if provider_type == "auto":
            try:
                detected_provider, detected_balance = await supplier_sync.detect_provider(
                    api_url, raw_api_key
                )
            except SupplierError:
                provider_type = "auto"
            else:
                provider_type = detected_provider
                balance_vnd = detected_balance.balance_vnd
                status = "connected"

        source = await bot_config.create_supplier_source(
            bot_id,
            tenant_id=scope_tenant_id,
            name=form.name,
            provider_type=provider_type,
            api_url=api_url,
            api_key_encrypted=cipher.encrypt(raw_api_key),
            status=status,
            balance_vnd=balance_vnd,
        )
        if source is None:
            raise HTTPException(404, detail="bot_not_found")
        return _supplier_source_view(source, cipher)

    @app.put(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}")
    async def update_supplier_source_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        form: SupplierSourceUpdateForm,
        session: Session,
        bot_config: BotConfig,
        cipher: Cipher,
    ) -> SupplierSourceView:
        api_url = _validate_http_url(form.api_url)
        raw_api_key = form.api_key.get_secret_value().strip() if form.api_key else ""
        encrypted_key = cipher.encrypt(raw_api_key) if raw_api_key else None
        result, source = await bot_config.update_supplier_source(
            bot_id,
            source_id,
            tenant_id=_tenant_scope(session),
            name=form.name,
            provider_type=form.provider_type,
            api_url=api_url,
            api_key_encrypted=encrypted_key,
            status=form.status,
        )
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND or source is None:
            raise HTTPException(404, detail="source_not_found")
        return _supplier_source_view(source, cipher)

    @app.delete(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}", status_code=204)
    async def delete_supplier_source_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        session: Session,
        bot_config: BotConfig,
    ) -> Response:
        result = await bot_config.delete_supplier_source(
            bot_id, source_id, tenant_id=_tenant_scope(session)
        )
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND:
            raise HTTPException(404, detail="source_not_found")
        if result == SupplierSourceResultStatus.SOURCE_IN_USE:
            raise HTTPException(409, detail="supplier_source_in_use")
        return Response(status_code=204)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}/test")
    async def test_supplier_source_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        session: Session,
        supplier_sync: SupplierSync,
        cipher: Cipher,
    ) -> SupplierSourceView:
        try:
            result, source = await supplier_sync.test_source(
                bot_id, source_id, tenant_id=_tenant_scope(session)
            )
        except SupplierError as exc:
            _raise_supplier_http_error(exc)
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND or source is None:
            raise HTTPException(404, detail="source_not_found")
        return _supplier_source_view(source, cipher)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}/sync")
    async def sync_supplier_source_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        session: Session,
        supplier_sync: SupplierSync,
        bot_runtime: BotRuntime,
        cipher: Cipher,
    ) -> SupplierSyncResultView:
        try:
            result, sync_result = await supplier_sync.sync_source(
                bot_id,
                source_id,
                tenant_id=_tenant_scope(session),
                actor_user_id=session.user_id,
                notify_restock=True,
                bot_runtime=bot_runtime,
            )
        except SupplierError as exc:
            _raise_supplier_http_error(exc)
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND or sync_result is None:
            raise HTTPException(404, detail="source_not_found")
        return SupplierSyncResultView(
            source=_supplier_source_view(sync_result.source, cipher),
            created=sync_result.created,
            updated=sync_result.updated,
            out_of_stock=sync_result.out_of_stock,
            total_remote=sync_result.total_remote,
            balance_vnd=sync_result.balance_vnd,
            restock_count=len(sync_result.restock_events),
            notifications_sent=sync_result.notifications_sent,
        )

    @app.post(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}/grouping/preview")
    async def preview_supplier_grouping_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        form: CategoryGroupingConfigForm,
        session: Session,
        supplier_sync: SupplierSync,
    ) -> GroupingPreviewView:
        result, preview = await supplier_sync.preview_grouping(
            bot_id,
            source_id,
            _form_to_grouping_config(form),
            tenant_id=_tenant_scope(session),
        )
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND or preview is None:
            raise HTTPException(404, detail="source_not_found")
        return GroupingPreviewView(
            total_products=preview.total_products,
            locked_count=preview.locked_count,
            unmatched_count=preview.unmatched_count,
            buckets=_grouping_bucket_views(preview.buckets),
        )

    @app.post(f"{PREFIX}/bots/{{bot_id}}/sources/{{source_id}}/grouping/apply")
    async def apply_supplier_grouping_endpoint(
        bot_id: BotId,
        source_id: SourceId,
        form: CategoryGroupingConfigForm,
        session: Session,
        supplier_sync: SupplierSync,
        cipher: Cipher,
    ) -> GroupingApplyView:
        result, applied = await supplier_sync.apply_grouping(
            bot_id,
            source_id,
            _form_to_grouping_config(form),
            tenant_id=_tenant_scope(session),
            actor_user_id=session.user_id,
        )
        if result == SupplierSourceResultStatus.BOT_NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if result == SupplierSourceResultStatus.SOURCE_NOT_FOUND or applied is None:
            raise HTTPException(404, detail="source_not_found")
        return GroupingApplyView(
            source=_supplier_source_view(applied.source, cipher),
            moved_count=applied.moved_count,
            locked_count=applied.locked_count,
            categories_created=applied.categories_created,
            buckets=_grouping_bucket_views(applied.buckets),
        )

    @app.post(f"{PREFIX}/bots/{{bot_id}}/activate")
    async def activate_bot_endpoint(
        bot_id: BotId,
        session: Session,
        bot_config: BotConfig,
        cipher: Cipher,
        bot_runtime: BotRuntime,
    ) -> BotConfigView:
        scope_tenant_id = _tenant_scope(session)
        status, snapshot = await bot_config.activate_bot(bot_id, tenant_id=scope_tenant_id)
        if status == BotActivateStatus.NOT_FOUND:
            raise HTTPException(404, detail="bot_not_found")
        if status == BotActivateStatus.SETUP_INCOMPLETE or snapshot is None:
            raise HTTPException(409, detail="setup_incomplete")
        if bot_runtime.webhook_base_url:
            await _best_effort_runtime_sync(
                bot_runtime, bot_id, tenant_id=scope_tenant_id, reason="activation"
            )
        return _bot_config_view(snapshot, cipher)

    @app.post(f"{PREFIX}/bots/{{bot_id}}/runtime/sync", response_model=RuntimeSyncView)
    async def sync_bot_runtime_endpoint(
        bot_id: BotId,
        session: Session,
        bot_runtime: BotRuntime,
    ) -> RuntimeSyncView:
        try:
            result = await bot_runtime.sync_bot_runtime(bot_id, tenant_id=_tenant_scope(session))
        except (InvalidToken, TelegramUnauthorizedError, TokenValidationError, ValueError):
            raise HTTPException(400, detail="invalid_bot_token") from None
        except TelegramNetworkError:
            raise HTTPException(502, detail="telegram_unreachable") from None
        if result is None:
            raise HTTPException(404, detail="bot_not_found")
        return RuntimeSyncView(
            bot_id=result.bot_id,
            status=result.status,
            commands_synced=result.commands_synced,
            webhook_configured=result.webhook_configured,
            webhook_deleted=result.webhook_deleted,
        )

    # Super Admin Platform Endpoints
    @app.get(f"{PREFIX}/platform/tenants")
    async def list_tenants(_admin: SuperAdmin, platform: Platform) -> list[TenantView]:
        rows = await platform.list_tenants_with_details()
        return [_tenant_view(row) for row in rows]

    @app.post(f"{PREFIX}/platform/tenants", status_code=201)
    async def create_tenant(
        form: TenantCreateForm, _admin: SuperAdmin, platform: Platform
    ) -> TenantView:
        pw_hash = hash_password(form.owner_password.get_secret_value())
        status, created = await platform.create_tenant_with_owner(
            name=form.name,
            slug=form.slug,
            max_bots=form.max_bots,
            owner_email=form.owner_email,
            owner_password_hash=pw_hash,
            owner_display_name=form.owner_display_name,
            owner_telegram_user_id=form.owner_telegram_user_id,
        )
        if status == TenantCreateStatus.SLUG_EXISTS:
            raise HTTPException(409, detail="slug_exists")
        if status == TenantCreateStatus.EMAIL_EXISTS or created is None:
            raise HTTPException(409, detail="email_exists")
        return _tenant_view(created)

    @app.put(f"{PREFIX}/platform/tenants/{{tenant_id}}")
    async def update_tenant(
        tenant_id: TenantId,
        form: TenantUpdateForm,
        _admin: SuperAdmin,
        platform: Platform,
        sessions_repo: SessionsRepo,
    ) -> TenantView:
        updated = await platform.update_tenant(
            tenant_id, name=form.name, max_bots=form.max_bots, status=form.status
        )
        if updated is None:
            raise HTTPException(404, detail="tenant_not_found")
        if form.status == "suspended":
            await sessions_repo.revoke_for_tenant(tenant_id)
        return _tenant_view(updated)

    @app.post(f"{PREFIX}/platform/tenants/{{tenant_id}}/users", status_code=201)
    async def create_tenant_user(
        tenant_id: TenantId,
        form: TenantUserCreateForm,
        _admin: SuperAdmin,
        platform: Platform,
    ) -> PlatformUserView:
        pw_hash = hash_password(form.password.get_secret_value())
        status, user = await platform.create_tenant_user(
            tenant_id,
            email=form.email,
            password_hash=pw_hash,
            display_name=form.display_name,
            telegram_user_id=form.telegram_user_id,
        )
        if status == UserCreateStatus.TENANT_NOT_FOUND:
            raise HTTPException(404, detail="tenant_not_found")
        if status == UserCreateStatus.EMAIL_EXISTS or user is None:
            raise HTTPException(409, detail="email_exists")
        return _user_view(user)

    @app.put(f"{PREFIX}/platform/users/{{user_id}}")
    async def update_platform_user(
        user_id: UserId,
        form: TenantUserUpdateForm,
        _admin: SuperAdmin,
        platform: Platform,
        sessions_repo: SessionsRepo,
    ) -> PlatformUserView:
        existing = await platform.get_user_by_id(user_id)
        if existing is None or existing.role == "super_admin":
            raise HTTPException(404, detail="user_not_found")
        new_hash = (
            hash_password(form.new_password.get_secret_value())
            if form.new_password is not None
            else None
        )
        updated = await platform.update_user(
            user_id,
            display_name=form.display_name,
            is_active=form.is_active,
            password_hash=new_hash,
            telegram_user_id=form.telegram_user_id,
            update_telegram_user_id=form.update_telegram_user_id,
        )
        if updated is None:
            raise HTTPException(404, detail="user_not_found")
        if form.is_active is False or new_hash is not None:
            await sessions_repo.revoke_for_user(user_id)
        return _user_view(updated)

    # Bot-Scoped Catalog Endpoints
    @app.get(f"{PREFIX}/categories")
    async def category_list(
        active_bot: ActiveBot,
        catalog: Catalog,
        offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        status: Literal["all", "published", "hidden"] = "all",
        q: Annotated[str, Query(max_length=120)] = "",
    ) -> CategoryPage:
        scoped_catalog = catalog.for_bot(active_bot.id)
        is_visible = {"published": True, "hidden": False}.get(status)
        items, total, counts = await scoped_catalog.get_admin_category_page(
            offset=offset, limit=limit, is_visible=is_visible, query=q
        )
        return CategoryPage(
            items=[_category_view(category, count) for category, count in items],
            total=total,
            has_more=offset + len(items) < total,
            counts=StatusCounts(**counts),
        )

    @app.get(f"{PREFIX}/categories/options")
    async def category_options(active_bot: ActiveBot, catalog: Catalog) -> list[CategoryOption]:
        categories = await catalog.for_bot(active_bot.id).list_admin_category_options()
        return [CategoryOption.model_validate(item) for item in categories]

    @app.post(f"{PREFIX}/categories", status_code=201)
    async def create_category(
        form: CategoryForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> CategoryView:
        change = CategoryChange(CategoryOperation.CREATE, **form.model_dump())
        return await save_category(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/categories/order", status_code=204)
    async def reorder_categories(
        form: CategoryIdsForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        updated = await catalog.for_bot(active_bot.id).reorder_categories(
            form.category_ids,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if not updated:
            raise HTTPException(404, detail="category_not_found")
        return Response(status_code=204)

    @app.put(f"{PREFIX}/categories/visibility", status_code=204)
    async def set_bulk_visibility(
        form: CategoryBulkVisibility, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        updated = await catalog.for_bot(active_bot.id).set_categories_visibility(
            form.category_ids,
            is_visible=form.is_visible,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if not updated:
            raise HTTPException(404, detail="category_not_found")
        return Response(status_code=204)

    @app.post(f"{PREFIX}/categories/bulk-delete", status_code=204)
    async def bulk_delete_categories(
        form: CategoryIdsForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        result = await catalog.for_bot(active_bot.id).delete_categories(
            form.category_ids,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if result == CategoryDeleteResult.NOT_FOUND:
            raise HTTPException(404, detail="category_not_found")
        if result == CategoryDeleteResult.HAS_PRODUCTS:
            raise HTTPException(409, detail="category_has_products")
        if result == CategoryDeleteResult.HAS_STORE_DATA:
            raise HTTPException(409, detail="category_has_store_data")
        return Response(status_code=204)

    @app.put(f"{PREFIX}/categories/{{category_id}}")
    async def edit_category(
        category_id: CategoryId,
        form: CategoryForm,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> CategoryView:
        change = CategoryChange(CategoryOperation.EDIT, category_id, **form.model_dump())
        return await save_category(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/categories/{{category_id}}/order")
    async def set_category_order(
        category_id: CategoryId,
        form: CategoryOrder,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> CategoryView:
        change = CategoryChange(CategoryOperation.REORDER, category_id, sort_order=form.sort_order)
        return await save_category(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/categories/{{category_id}}/visibility")
    async def set_visibility(
        category_id: CategoryId,
        form: VisibilityForm,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> CategoryView:
        operation = CategoryOperation.PUBLISH if form.is_visible else CategoryOperation.HIDE
        return await save_category(
            catalog.for_bot(active_bot.id), session, CategoryChange(operation, category_id)
        )

    @app.delete(f"{PREFIX}/categories/{{category_id}}", status_code=204)
    async def delete_category(
        category_id: CategoryId, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        result = await catalog.for_bot(active_bot.id).delete_category(
            category_id,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if result == CategoryDeleteResult.NOT_FOUND:
            raise HTTPException(404, detail="category_not_found")
        if result == CategoryDeleteResult.HAS_PRODUCTS:
            raise HTTPException(409, detail="category_has_products")
        if result == CategoryDeleteResult.HAS_STORE_DATA:
            raise HTTPException(409, detail="category_has_store_data")
        return Response(status_code=204)

    @app.get(f"{PREFIX}/products")
    async def product_list(
        active_bot: ActiveBot,
        catalog: Catalog,
        offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        status: Literal["all", "published", "hidden"] = "all",
        category_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
        source_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
        stock: Literal["all", "in_stock", "out_of_stock"] = "all",
        q: Annotated[str, Query(max_length=120)] = "",
    ) -> ProductPage:
        is_visible = {"published": True, "hidden": False}.get(status)
        items, total, counts = await catalog.for_bot(active_bot.id).get_admin_product_page(
            offset=offset,
            limit=limit,
            is_visible=is_visible,
            category_id=category_id,
            source_id=source_id,
            stock=stock,
            query=q,
        )
        return ProductPage(
            items=[_product_view(item) for item in items],
            total=total,
            has_more=offset + len(items) < total,
            counts=StatusCounts(**counts),
        )

    @app.post(f"{PREFIX}/products", status_code=201)
    async def create_product(
        form: ProductForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> ProductView:
        change = ProductChange(
            ProductOperation.CREATE,
            category_id=form.category_id,
            name_vi=form.name_vi,
            name_en=form.name_en,
            description_vi=form.description_vi,
            description_en=form.description_en,
            price_vnd=form.price_vnd,
            sort_order=form.sort_order,
            pricing_mode=form.pricing_mode,
            stock_quantity=form.stock_quantity,
            update_stock="stock_quantity" in form.model_fields_set,
            fulfillment_mode=form.fulfillment_mode,
            unit_cost_vnd=form.unit_cost_vnd,
            update_unit_cost="unit_cost_vnd" in form.model_fields_set,
        )
        return await save_product(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/products/order", status_code=204)
    async def reorder_products(
        form: ProductIdsForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        updated = await catalog.for_bot(active_bot.id).reorder_products(
            form.product_ids,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if not updated:
            raise HTTPException(404, detail="product_not_found")
        return Response(status_code=204)

    @app.put(f"{PREFIX}/products/visibility", status_code=204)
    async def set_bulk_product_visibility(
        form: ProductBulkVisibility, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        updated = await catalog.for_bot(active_bot.id).set_products_visibility(
            form.product_ids,
            is_visible=form.is_visible,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if not updated:
            raise HTTPException(404, detail="product_not_found")
        return Response(status_code=204)

    @app.post(f"{PREFIX}/products/bulk-delete", status_code=204)
    async def bulk_delete_products(
        form: ProductIdsForm, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        result = await catalog.for_bot(active_bot.id).delete_products(
            form.product_ids,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if result == ProductDeleteResult.NOT_FOUND:
            raise HTTPException(404, detail="product_not_found")
        if result == ProductDeleteResult.HAS_STORE_DATA:
            raise HTTPException(409, detail="product_has_store_data")
        return Response(status_code=204)

    @app.put(f"{PREFIX}/products/{{product_id}}")
    async def edit_product(
        product_id: ProductId,
        form: ProductForm,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> ProductView:
        change = ProductChange(
            ProductOperation.EDIT,
            product_id,
            category_id=form.category_id,
            name_vi=form.name_vi,
            name_en=form.name_en,
            description_vi=form.description_vi,
            description_en=form.description_en,
            price_vnd=form.price_vnd,
            sort_order=form.sort_order,
            pricing_mode=form.pricing_mode,
            stock_quantity=form.stock_quantity,
            update_stock="stock_quantity" in form.model_fields_set,
            fulfillment_mode=form.fulfillment_mode,
            unit_cost_vnd=form.unit_cost_vnd,
            update_unit_cost="unit_cost_vnd" in form.model_fields_set,
        )
        return await save_product(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/products/{{product_id}}/order")
    async def set_product_order(
        product_id: ProductId,
        form: CategoryOrder,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> ProductView:
        change = ProductChange(ProductOperation.REORDER, product_id, sort_order=form.sort_order)
        return await save_product(catalog.for_bot(active_bot.id), session, change)

    @app.put(f"{PREFIX}/products/{{product_id}}/visibility")
    async def set_product_visibility(
        product_id: ProductId,
        form: VisibilityForm,
        session: Session,
        active_bot: ActiveBot,
        catalog: Catalog,
    ) -> ProductView:
        operation = ProductOperation.PUBLISH if form.is_visible else ProductOperation.HIDE
        return await save_product(
            catalog.for_bot(active_bot.id), session, ProductChange(operation, product_id)
        )

    @app.delete(f"{PREFIX}/products/{{product_id}}", status_code=204)
    async def delete_product(
        product_id: ProductId, session: Session, active_bot: ActiveBot, catalog: Catalog
    ) -> Response:
        result = await catalog.for_bot(active_bot.id).delete_product(
            product_id,
            actor_telegram_id=session.telegram_user_id,
            actor_user_id=session.user_id,
        )
        if result == ProductDeleteResult.NOT_FOUND:
            raise HTTPException(404, detail="product_not_found")
        if result == ProductDeleteResult.HAS_STORE_DATA:
            raise HTTPException(409, detail="product_has_store_data")
        return Response(status_code=204)

    return app


def create_default_app() -> FastAPI:
    return create_app(load_admin_settings(), load_database_url())
