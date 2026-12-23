from dataclasses import dataclass
from enum import StrEnum
from secrets import token_urlsafe

from sqlalchemy import ScalarSelect, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.models import (
    BankEvent,
    BotInstance,
    BotMenu,
    BotSetting,
    BotWallet,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    PlatformUser,
    StoreAuditEvent,
    Tenant,
    WalletTopup,
)
from resellerbot_studio.menu.templates import menu_template


class TenantCreateStatus(StrEnum):
    CREATED = "created"
    SLUG_EXISTS = "slug_exists"
    EMAIL_EXISTS = "email_exists"


class UserCreateStatus(StrEnum):
    CREATED = "created"
    TENANT_NOT_FOUND = "tenant_not_found"
    EMAIL_EXISTS = "email_exists"


class BotCreateStatus(StrEnum):
    CREATED = "created"
    TENANT_NOT_FOUND = "tenant_not_found"
    TENANT_SUSPENDED = "tenant_suspended"
    QUOTA_EXCEEDED = "quota_exceeded"
    SLUG_EXISTS = "slug_exists"


class BotVerificationStatus(StrEnum):
    VERIFIED = "verified"
    NOT_FOUND = "not_found"
    TOKEN_CHANGED = "token_changed"
    TELEGRAM_BOT_CONFLICT = "telegram_bot_conflict"


class BotDeleteStatus(StrEnum):
    DELETED = "deleted"
    NOT_FOUND = "not_found"
    PROTECTED = "protected"
    HAS_STORE_DATA = "has_store_data"


@dataclass(frozen=True)
class TenantWithDetails:
    tenant: Tenant
    bot_count: int
    users: list[PlatformUser]


@dataclass(frozen=True)
class BotWithCounts:
    bot: BotInstance
    tenant_name: str
    tenant_slug: str
    category_count: int
    product_count: int


def _bot_category_count_subquery() -> ScalarSelect[int]:
    return (
        select(func.count(CatalogCategory.id))
        .where(CatalogCategory.bot_id == BotInstance.id)
        .correlate(BotInstance)
        .scalar_subquery()
    )


def _bot_product_count_subquery() -> ScalarSelect[int]:
    return (
        select(func.count(CatalogProduct.id))
        .where(CatalogProduct.bot_id == BotInstance.id)
        .correlate(BotInstance)
        .scalar_subquery()
    )


class PlatformRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def ensure_bootstrap_super_admin(
        self,
        *,
        email: str,
        password_hash: str,
        owner_telegram_id: int | None = None,
    ) -> None:
        normalized_email = email.strip().casefold()
        async with self._sessions.begin() as session:
            existing_admin = await session.scalar(
                select(PlatformUser.id).where(PlatformUser.role == "super_admin").limit(1)
            )
            if existing_admin is None:
                existing_by_email = await session.scalar(
                    select(PlatformUser).where(PlatformUser.email == normalized_email)
                )
                if existing_by_email is None:
                    session.add(
                        PlatformUser(
                            email=normalized_email,
                            password_hash=password_hash,
                            display_name="Super Admin",
                            role="super_admin",
                            tenant_id=None,
                            telegram_user_id=owner_telegram_id,
                            is_active=True,
                        )
                    )
            if owner_telegram_id is not None:
                flagship_bot = await session.get(BotInstance, 1)
                if flagship_bot is not None and flagship_bot.owner_telegram_id is None:
                    flagship_bot.owner_telegram_id = owner_telegram_id

    async def get_user_by_email(self, email: str) -> tuple[PlatformUser, Tenant | None] | None:
        normalized = email.strip().casefold()
        statement = (
            select(PlatformUser, Tenant)
            .outerjoin(Tenant, PlatformUser.tenant_id == Tenant.id)
            .where(PlatformUser.email == normalized)
        )
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            user, tenant = row
            return user, tenant

    async def get_user_by_id(self, user_id: int) -> PlatformUser | None:
        async with self._sessions() as session:
            return await session.get(PlatformUser, user_id)

    async def update_password(self, user_id: int, password_hash: str) -> bool:
        async with self._sessions.begin() as session:
            user = await session.get(PlatformUser, user_id)
            if user is None:
                return False
            user.password_hash = password_hash
            return True

    async def list_tenants_with_details(self) -> list[TenantWithDetails]:
        async with self._sessions() as session:
            tenants = list((await session.scalars(select(Tenant).order_by(Tenant.id))).all())
            bot_counts_rows = (
                await session.execute(
                    select(BotInstance.tenant_id, func.count(BotInstance.id)).group_by(
                        BotInstance.tenant_id
                    )
                )
            ).all()
            bot_counts = {tenant_id: int(count) for tenant_id, count in bot_counts_rows}
            users = list(
                (
                    await session.scalars(
                        select(PlatformUser)
                        .where(PlatformUser.tenant_id.is_not(None))
                        .order_by(PlatformUser.id)
                    )
                ).all()
            )
            users_by_tenant: dict[int, list[PlatformUser]] = {}
            for user in users:
                if user.tenant_id is not None:
                    users_by_tenant.setdefault(user.tenant_id, []).append(user)

            return [
                TenantWithDetails(
                    tenant=tenant,
                    bot_count=bot_counts.get(tenant.id, 0),
                    users=users_by_tenant.get(tenant.id, []),
                )
                for tenant in tenants
            ]

    async def get_tenant_with_details(self, tenant_id: int) -> TenantWithDetails | None:
        async with self._sessions() as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                return None
            bot_count = (
                await session.scalar(
                    select(func.count(BotInstance.id)).where(BotInstance.tenant_id == tenant_id)
                )
                or 0
            )
            users = list(
                (
                    await session.scalars(
                        select(PlatformUser)
                        .where(PlatformUser.tenant_id == tenant_id)
                        .order_by(PlatformUser.id)
                    )
                ).all()
            )
            return TenantWithDetails(tenant=tenant, bot_count=int(bot_count), users=users)

    async def get_tenant(self, tenant_id: int) -> Tenant | None:
        async with self._sessions() as session:
            return await session.get(Tenant, tenant_id)

    async def create_tenant_with_owner(
        self,
        *,
        name: str,
        slug: str,
        max_bots: int,
        owner_email: str,
        owner_password_hash: str,
        owner_display_name: str,
        owner_telegram_user_id: int | None = None,
    ) -> tuple[TenantCreateStatus, TenantWithDetails | None]:
        normalized_email = owner_email.strip().casefold()
        normalized_slug = slug.strip().lower()
        try:
            async with self._sessions.begin() as session:
                if await session.scalar(select(Tenant.id).where(Tenant.slug == normalized_slug)):
                    return TenantCreateStatus.SLUG_EXISTS, None
                if await session.scalar(
                    select(PlatformUser.id).where(PlatformUser.email == normalized_email)
                ):
                    return TenantCreateStatus.EMAIL_EXISTS, None

                tenant = Tenant(
                    name=name.strip(),
                    slug=normalized_slug,
                    status="active",
                    max_bots=max_bots,
                )
                session.add(tenant)
                await session.flush()

                owner = PlatformUser(
                    email=normalized_email,
                    password_hash=owner_password_hash,
                    display_name=owner_display_name.strip(),
                    role="tenant_owner",
                    tenant_id=tenant.id,
                    telegram_user_id=owner_telegram_user_id,
                    is_active=True,
                )
                session.add(owner)
                await session.flush()
                tenant_id = tenant.id
        except IntegrityError:
            return TenantCreateStatus.SLUG_EXISTS, None

        return TenantCreateStatus.CREATED, await self.get_tenant_with_details(tenant_id)

    async def update_tenant(
        self, tenant_id: int, *, name: str, max_bots: int, status: str
    ) -> TenantWithDetails | None:
        async with self._sessions.begin() as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                return None
            tenant.name = name.strip()
            tenant.max_bots = max_bots
            tenant.status = status
        return await self.get_tenant_with_details(tenant_id)

    async def create_tenant_user(
        self,
        tenant_id: int,
        *,
        email: str,
        password_hash: str,
        display_name: str,
        telegram_user_id: int | None = None,
    ) -> tuple[UserCreateStatus, PlatformUser | None]:
        normalized_email = email.strip().casefold()
        try:
            async with self._sessions.begin() as session:
                tenant = await session.get(Tenant, tenant_id)
                if tenant is None:
                    return UserCreateStatus.TENANT_NOT_FOUND, None
                if await session.scalar(
                    select(PlatformUser.id).where(PlatformUser.email == normalized_email)
                ):
                    return UserCreateStatus.EMAIL_EXISTS, None
                user = PlatformUser(
                    email=normalized_email,
                    password_hash=password_hash,
                    display_name=display_name.strip(),
                    role="tenant_owner",
                    tenant_id=tenant_id,
                    telegram_user_id=telegram_user_id,
                    is_active=True,
                )
                session.add(user)
                await session.flush()
                await session.refresh(user)
                return UserCreateStatus.CREATED, user
        except IntegrityError:
            return UserCreateStatus.EMAIL_EXISTS, None

    async def update_user(
        self,
        user_id: int,
        *,
        display_name: str | None = None,
        is_active: bool | None = None,
        password_hash: str | None = None,
        telegram_user_id: int | None = None,
        update_telegram_user_id: bool = False,
    ) -> PlatformUser | None:
        async with self._sessions.begin() as session:
            user = await session.get(PlatformUser, user_id)
            if user is None:
                return None
            if display_name is not None:
                user.display_name = display_name.strip()
            if is_active is not None:
                user.is_active = is_active
            if password_hash is not None:
                user.password_hash = password_hash
            if update_telegram_user_id:
                user.telegram_user_id = telegram_user_id
            await session.flush()
            await session.refresh(user)
            return user

    async def list_bots_with_counts(self, *, tenant_id: int | None = None) -> list[BotWithCounts]:
        statement = (
            select(
                BotInstance,
                Tenant.name,
                Tenant.slug,
                _bot_category_count_subquery(),
                _bot_product_count_subquery(),
            )
            .join(Tenant, BotInstance.tenant_id == Tenant.id)
            .order_by(BotInstance.id)
        )
        if tenant_id is not None:
            statement = statement.where(BotInstance.tenant_id == tenant_id)
        async with self._sessions() as session:
            rows = (await session.execute(statement)).all()
            return [
                BotWithCounts(
                    bot=bot,
                    tenant_name=t_name,
                    tenant_slug=t_slug,
                    category_count=int(cat_count),
                    product_count=int(prod_count),
                )
                for bot, t_name, t_slug, cat_count, prod_count in rows
            ]

    async def get_bot_with_counts(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> BotWithCounts | None:
        statement = (
            select(
                BotInstance,
                Tenant.name,
                Tenant.slug,
                _bot_category_count_subquery(),
                _bot_product_count_subquery(),
            )
            .join(Tenant, BotInstance.tenant_id == Tenant.id)
            .where(BotInstance.id == bot_id)
        )
        if tenant_id is not None:
            statement = statement.where(BotInstance.tenant_id == tenant_id)
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            bot, t_name, t_slug, cat_count, prod_count = row
            return BotWithCounts(
                bot=bot,
                tenant_name=t_name,
                tenant_slug=t_slug,
                category_count=int(cat_count),
                product_count=int(prod_count),
            )

    async def get_bot(self, bot_id: int, *, tenant_id: int | None = None) -> BotInstance | None:
        statement = select(BotInstance).where(BotInstance.id == bot_id)
        if tenant_id is not None:
            statement = statement.where(BotInstance.tenant_id == tenant_id)
        async with self._sessions() as session:
            return await session.scalar(statement)

    async def get_first_bot_id(self, *, tenant_id: int | None = None) -> int | None:
        statement = select(BotInstance.id).order_by(BotInstance.id).limit(1)
        if tenant_id is not None:
            statement = statement.where(BotInstance.tenant_id == tenant_id)
        async with self._sessions() as session:
            return await session.scalar(statement)

    async def create_bot(
        self,
        tenant_id: int,
        *,
        name: str,
        slug: str,
        bot_token_encrypted: str | None,
        owner_telegram_id: int | None,
        status: str,
        webhook_secret: str,
    ) -> tuple[BotCreateStatus, BotWithCounts | None]:
        normalized_slug = slug.strip().lower()
        clean_name = name.strip()
        try:
            async with self._sessions.begin() as session:
                if session.bind.dialect.name == "sqlite":
                    await session.execute(
                        update(Tenant)
                        .where(Tenant.id == tenant_id)
                        .values(max_bots=Tenant.max_bots)
                    )
                tenant = await session.scalar(
                    select(Tenant).where(Tenant.id == tenant_id).with_for_update()
                )
                if tenant is None:
                    return BotCreateStatus.TENANT_NOT_FOUND, None
                if tenant.status != "active":
                    return BotCreateStatus.TENANT_SUSPENDED, None
                current_bots = (
                    await session.scalar(
                        select(func.count(BotInstance.id)).where(BotInstance.tenant_id == tenant_id)
                    )
                    or 0
                )
                if current_bots >= tenant.max_bots:
                    return BotCreateStatus.QUOTA_EXCEEDED, None

                duplicate = await session.scalar(
                    select(BotInstance.id).where(
                        BotInstance.tenant_id == tenant_id, BotInstance.slug == normalized_slug
                    )
                )
                if duplicate is not None:
                    return BotCreateStatus.SLUG_EXISTS, None

                bot = BotInstance(
                    tenant_id=tenant_id,
                    name=clean_name,
                    slug=normalized_slug,
                    bot_token_encrypted=bot_token_encrypted,
                    owner_telegram_id=owner_telegram_id,
                    status=status,
                    webhook_secret=webhook_secret,
                    enabled_modules=["store"],
                )
                session.add(bot)
                await session.flush()
                session.add(
                    BotMenu(
                        bot_id=bot.id,
                        published_config=menu_template("blank").model_dump(exclude_none=True),
                    )
                )
                session.add(
                    BotSetting(
                        bot_id=bot.id,
                        shop_name=clean_name,
                        completion_templates={},
                    )
                )
                bot_id = bot.id
        except IntegrityError:
            return BotCreateStatus.SLUG_EXISTS, None

        return BotCreateStatus.CREATED, await self.get_bot_with_counts(bot_id)

    async def update_bot(
        self,
        bot_id: int,
        *,
        tenant_id: int | None = None,
        name: str,
        owner_telegram_id: int | None,
        status: str,
        bot_token_encrypted: str | None = None,
        update_token: bool = False,
    ) -> BotWithCounts | None:
        filters = [BotInstance.id == bot_id]
        if tenant_id is not None:
            filters.append(BotInstance.tenant_id == tenant_id)
        values: dict[str, object] = {
            "name": name.strip(),
            "owner_telegram_id": owner_telegram_id,
            "status": status,
        }
        if update_token:
            values.update(
                bot_token_encrypted=bot_token_encrypted,
                telegram_bot_id=None,
                telegram_username=None,
                webhook_secret=token_urlsafe(32),
            )

        async with self._sessions.begin() as session:
            result = await session.execute(update(BotInstance).where(*filters).values(**values))
            if result.rowcount == 0:
                return None
            if update_token:
                await session.execute(
                    update(BotMenu)
                    .where(BotMenu.bot_id == bot_id)
                    .values(commands_synced_version=None)
                )
        return await self.get_bot_with_counts(bot_id, tenant_id=tenant_id)

    async def save_bot_verification(
        self,
        bot_id: int,
        *,
        telegram_bot_id: int,
        telegram_username: str | None,
        expected_bot_token_encrypted: str | None,
        bot_token_encrypted: str | None = None,
        tenant_id: int | None = None,
    ) -> tuple[BotVerificationStatus, BotWithCounts | None]:
        filters = [BotInstance.id == bot_id]
        if tenant_id is not None:
            filters.append(BotInstance.tenant_id == tenant_id)
        token_filter = (
            BotInstance.bot_token_encrypted.is_(None)
            if expected_bot_token_encrypted is None
            else BotInstance.bot_token_encrypted == expected_bot_token_encrypted
        )
        values: dict[str, object] = {
            "telegram_bot_id": telegram_bot_id,
            "telegram_username": telegram_username,
        }
        if bot_token_encrypted is not None:
            values.update(
                bot_token_encrypted=bot_token_encrypted,
                webhook_secret=token_urlsafe(32),
            )

        try:
            async with self._sessions.begin() as session:
                exists = await session.scalar(select(BotInstance.id).where(*filters))
                if exists is None:
                    return BotVerificationStatus.NOT_FOUND, None
                conflict = await session.scalar(
                    select(BotInstance.id).where(
                        BotInstance.telegram_bot_id == telegram_bot_id, BotInstance.id != bot_id
                    )
                )
                if conflict is not None:
                    return BotVerificationStatus.TELEGRAM_BOT_CONFLICT, None

                result = await session.execute(
                    update(BotInstance).where(*filters, token_filter).values(**values)
                )
                if result.rowcount == 0:
                    if await session.scalar(select(BotInstance.id).where(*filters)) is None:
                        return BotVerificationStatus.NOT_FOUND, None
                    return BotVerificationStatus.TOKEN_CHANGED, None
                if bot_token_encrypted is not None:
                    await session.execute(
                        update(BotMenu)
                        .where(BotMenu.bot_id == bot_id)
                        .values(commands_synced_version=None)
                    )
        except IntegrityError:
            return BotVerificationStatus.TELEGRAM_BOT_CONFLICT, None

        return (
            BotVerificationStatus.VERIFIED,
            await self.get_bot_with_counts(bot_id, tenant_id=tenant_id),
        )

    async def _bot_has_store_data_in_session(self, session: AsyncSession, bot_id: int) -> bool:
        for model in (BotWallet, Order, WalletTopup, BankEvent, InventoryItem, StoreAuditEvent):
            exists = await session.scalar(
                select(model.bot_id).where(model.bot_id == bot_id).limit(1)
            )
            if exists is not None:
                return True
        return False

    async def bot_has_store_data(self, bot_id: int, *, tenant_id: int | None = None) -> bool:
        async with self._sessions() as session:
            statement = select(BotInstance.id).where(BotInstance.id == bot_id)
            if tenant_id is not None:
                statement = statement.where(BotInstance.tenant_id == tenant_id)
            if await session.scalar(statement) is None:
                return False
            return await self._bot_has_store_data_in_session(session, bot_id)

    async def delete_bot(self, bot_id: int, *, tenant_id: int | None = None) -> BotDeleteStatus:
        if bot_id == 1:
            bot = await self.get_bot(bot_id, tenant_id=tenant_id)
            if bot is None:
                return BotDeleteStatus.NOT_FOUND
            return BotDeleteStatus.PROTECTED

        try:
            async with self._sessions.begin() as session:
                statement = select(BotInstance).where(BotInstance.id == bot_id)
                if tenant_id is not None:
                    statement = statement.where(BotInstance.tenant_id == tenant_id)
                bot = await session.scalar(statement)
                if bot is None:
                    return BotDeleteStatus.NOT_FOUND
                if await self._bot_has_store_data_in_session(session, bot_id):
                    return BotDeleteStatus.HAS_STORE_DATA
                await session.delete(bot)
        except IntegrityError:
            return BotDeleteStatus.HAS_STORE_DATA
        return BotDeleteStatus.DELETED
