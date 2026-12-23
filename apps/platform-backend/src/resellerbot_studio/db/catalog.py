from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import ScalarSelect, case, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.catalog_admin import (
    CategoryChange,
    CategoryOperation,
    ProductChange,
    ProductOperation,
)
from resellerbot_studio.db.inventory import available_count, available_counts_by_product
from resellerbot_studio.db.models import (
    BotSetting,
    CatalogAdminAudit,
    CatalogCategory,
    CatalogProduct,
    InventoryItem,
    Order,
    SupplierSource,
)
from resellerbot_studio.suppliers.pricing import calculate_reseller_price_vnd


class CategoryDeleteResult(StrEnum):
    DELETED = "deleted"
    NOT_FOUND = "not_found"
    HAS_PRODUCTS = "has_products"
    HAS_STORE_DATA = "has_store_data"


class ProductDeleteResult(StrEnum):
    DELETED = "deleted"
    NOT_FOUND = "not_found"
    HAS_STORE_DATA = "has_store_data"


class ProductSaveStatus(StrEnum):
    SAVED = "saved"
    NOT_FOUND = "not_found"
    CATEGORY_NOT_FOUND = "category_not_found"
    FULFILLMENT_LOCKED = "fulfillment_locked"
    INVALID_FULFILLMENT_MODE = "invalid_fulfillment_mode"


@dataclass(frozen=True)
class ProductAdminRow:
    product: CatalogProduct
    category_name_en: str
    category_name_vi: str
    category_is_visible: bool
    source_name: str | None = None


def _like_pattern(query: str) -> str | None:
    text = query.strip()
    if not text:
        return None
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _inventory_available_subquery(bot_id: int) -> ScalarSelect[int]:
    return (
        select(func.count(InventoryItem.id))
        .where(
            InventoryItem.bot_id == bot_id,
            InventoryItem.product_id == CatalogProduct.id,
            InventoryItem.status == "available",
        )
        .correlate(CatalogProduct)
        .scalar_subquery()
    )


def _in_stock(bot_id: int):
    return case(
        (CatalogProduct.fulfillment_mode == "inventory", _inventory_available_subquery(bot_id) > 0),
        else_=or_(CatalogProduct.stock_quantity.is_(None), CatalogProduct.stock_quantity > 0),
    )


def _category_product_count_subquery(bot_id: int) -> ScalarSelect[int]:
    return (
        select(func.count(CatalogProduct.id))
        .where(
            CatalogProduct.category_id == CatalogCategory.id,
            CatalogProduct.bot_id == bot_id,
        )
        .correlate(CatalogCategory)
        .scalar_subquery()
    )


def _status_counts(
    all_count: int, published_count: int, hidden_count: int, is_visible: bool | None
) -> tuple[int, dict[str, int]]:
    counts = {
        "all": int(all_count),
        "published": int(published_count),
        "hidden": int(hidden_count),
    }
    if is_visible is True:
        total = counts["published"]
    elif is_visible is False:
        total = counts["hidden"]
    else:
        total = counts["all"]
    return total, counts


class CatalogRepository:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], *, bot_id: int = 1
    ) -> None:
        self._sessions = session_factory
        self._bot_id = bot_id

    @property
    def bot_id(self) -> int:
        return self._bot_id

    def for_bot(self, bot_id: int) -> "CatalogRepository":
        return CatalogRepository(self._sessions, bot_id=bot_id)

    async def list_categories(self, *, offset: int, limit: int) -> Sequence[CatalogCategory]:
        statement = (
            select(CatalogCategory)
            .where(CatalogCategory.bot_id == self._bot_id, CatalogCategory.is_visible)
            .order_by(CatalogCategory.sort_order, CatalogCategory.id)
            .offset(offset)
            .limit(limit)
        )
        async with self._sessions() as session:
            return (await session.scalars(statement)).all()

    async def category_stock(self, category_ids: Sequence[int]) -> dict[int, bool]:
        """Omit categories without visible products so their buttons stay neutral."""
        if not category_ids:
            return {}
        statement = (
            select(
                CatalogProduct.category_id, func.max(case((_in_stock(self._bot_id), 1), else_=0))
            )
            .where(
                CatalogProduct.bot_id == self._bot_id,
                CatalogProduct.category_id.in_(category_ids),
                CatalogProduct.is_visible,
            )
            .group_by(CatalogProduct.category_id)
        )
        async with self._sessions() as session:
            return {key: bool(value) for key, value in await session.execute(statement)}

    async def get_category(self, category_id: int) -> CatalogCategory | None:
        statement = select(CatalogCategory).where(
            CatalogCategory.bot_id == self._bot_id,
            CatalogCategory.id == category_id,
            CatalogCategory.is_visible,
        )
        async with self._sessions() as session:
            return await session.scalar(statement)

    async def list_admin_categories(self, *, offset: int, limit: int) -> Sequence[CatalogCategory]:
        statement = (
            select(CatalogCategory)
            .where(CatalogCategory.bot_id == self._bot_id)
            .order_by(CatalogCategory.sort_order, CatalogCategory.id)
            .offset(offset)
            .limit(limit)
        )
        async with self._sessions() as session:
            return (await session.scalars(statement)).all()

    async def list_admin_category_options(self) -> Sequence[CatalogCategory]:
        statement = (
            select(CatalogCategory)
            .where(CatalogCategory.bot_id == self._bot_id)
            .order_by(CatalogCategory.sort_order, CatalogCategory.id)
        )
        async with self._sessions() as session:
            return (await session.scalars(statement)).all()

    async def get_admin_category_page(
        self, *, offset: int, limit: int, is_visible: bool | None, query: str = ""
    ) -> tuple[list[tuple[CatalogCategory, int]], int, dict[str, int]]:
        pattern = _like_pattern(query)
        search_filter = (
            or_(
                CatalogCategory.name_en.ilike(pattern, escape="\\"),
                CatalogCategory.name_vi.ilike(pattern, escape="\\"),
            )
            if pattern is not None
            else None
        )

        categories = select(CatalogCategory, _category_product_count_subquery(self._bot_id)).where(
            CatalogCategory.bot_id == self._bot_id
        )
        counts_query = select(
            func.count(CatalogCategory.id),
            func.coalesce(func.sum(case((CatalogCategory.is_visible.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(case((CatalogCategory.is_visible.is_(False), 1), else_=0)), 0),
        ).where(CatalogCategory.bot_id == self._bot_id)
        if search_filter is not None:
            categories = categories.where(search_filter)
            counts_query = counts_query.where(search_filter)
        if is_visible is not None:
            categories = categories.where(CatalogCategory.is_visible.is_(is_visible))

        page = (
            categories.order_by(CatalogCategory.sort_order, CatalogCategory.id)
            .offset(offset)
            .limit(limit)
        )
        async with self._sessions() as session:
            all_count, published_count, hidden_count = (await session.execute(counts_query)).one()
            rows = (await session.execute(page)).all()
            items = [(category, int(count)) for category, count in rows]
            total, counts = _status_counts(all_count, published_count, hidden_count, is_visible)
            return items, total, counts

    async def get_admin_category(self, category_id: int) -> CatalogCategory | None:
        statement = select(CatalogCategory).where(
            CatalogCategory.bot_id == self._bot_id, CatalogCategory.id == category_id
        )
        async with self._sessions() as session:
            return await session.scalar(statement)

    async def get_admin_category_with_count(
        self, category_id: int
    ) -> tuple[CatalogCategory, int] | None:
        statement = select(CatalogCategory, _category_product_count_subquery(self._bot_id)).where(
            CatalogCategory.bot_id == self._bot_id, CatalogCategory.id == category_id
        )
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            category, count = row
            return category, int(count)

    async def save_category(
        self,
        change: CategoryChange,
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> int | None:
        values = change.values()
        async with self._sessions.begin() as session:
            if change.operation == CategoryOperation.CREATE:
                category = CatalogCategory(bot_id=self._bot_id, **values)
                session.add(category)
                await session.flush()
            else:
                if change.category_id is None:
                    return None
                category = await session.scalar(
                    select(CatalogCategory).where(
                        CatalogCategory.bot_id == self._bot_id,
                        CatalogCategory.id == change.category_id,
                    )
                )
                if category is None:
                    return None
                if all(getattr(category, key) == value for key, value in values.items()):
                    return category.id
                for key, value in values.items():
                    setattr(category, key, value)
            category_id = category.id
            session.add(
                CatalogAdminAudit(
                    bot_id=self._bot_id,
                    actor_telegram_id=actor_telegram_id,
                    actor_user_id=actor_user_id,
                    action=change.operation.value,
                    entity_type="category",
                    entity_id=category_id,
                )
            )
        return category_id

    async def _products_have_store_data(
        self, session: AsyncSession, product_ids: Sequence[int]
    ) -> bool:
        if not product_ids:
            return False
        has_inventory = await session.scalar(
            select(InventoryItem.id)
            .where(
                InventoryItem.bot_id == self._bot_id,
                InventoryItem.product_id.in_(product_ids),
            )
            .limit(1)
        )
        if has_inventory is not None:
            return True
        has_active_order = await session.scalar(
            select(Order.id)
            .where(
                Order.bot_id == self._bot_id,
                Order.product_id_snapshot.in_(product_ids),
                Order.status.in_(("pending", "processing")),
            )
            .limit(1)
        )
        return has_active_order is not None

    async def _cascade_delete_categories(
        self,
        category_ids: Sequence[int],
        *,
        actor_telegram_id: int | None,
        actor_user_id: int | None,
    ) -> CategoryDeleteResult:
        try:
            async with self._sessions.begin() as session:
                categories = list(
                    (
                        await session.scalars(
                            select(CatalogCategory)
                            .where(
                                CatalogCategory.bot_id == self._bot_id,
                                CatalogCategory.id.in_(category_ids),
                            )
                            .order_by(CatalogCategory.id)
                        )
                    ).all()
                )
                if len(categories) != len(category_ids):
                    return CategoryDeleteResult.NOT_FOUND
                product_ids = list(
                    (
                        await session.scalars(
                            select(CatalogProduct.id)
                            .where(
                                CatalogProduct.bot_id == self._bot_id,
                                CatalogProduct.category_id.in_(category_ids),
                            )
                            .order_by(CatalogProduct.id)
                        )
                    ).all()
                )
                if await self._products_have_store_data(session, product_ids):
                    return CategoryDeleteResult.HAS_STORE_DATA
                if product_ids:
                    await session.execute(
                        delete(CatalogProduct).where(
                            CatalogProduct.bot_id == self._bot_id,
                            CatalogProduct.category_id.in_(category_ids),
                        )
                    )
                for category in categories:
                    await session.delete(category)
                await session.flush()
                for product_id in product_ids:
                    session.add(
                        CatalogAdminAudit(
                            bot_id=self._bot_id,
                            actor_telegram_id=actor_telegram_id,
                            actor_user_id=actor_user_id,
                            action=ProductOperation.DELETE.value,
                            entity_type="product",
                            entity_id=product_id,
                        )
                    )
                for category in categories:
                    session.add(
                        CatalogAdminAudit(
                            bot_id=self._bot_id,
                            actor_telegram_id=actor_telegram_id,
                            actor_user_id=actor_user_id,
                            action=CategoryOperation.DELETE.value,
                            entity_type="category",
                            entity_id=category.id,
                        )
                    )
        except IntegrityError:
            return CategoryDeleteResult.HAS_STORE_DATA
        return CategoryDeleteResult.DELETED

    async def delete_category(
        self,
        category_id: int,
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> CategoryDeleteResult:
        return await self._cascade_delete_categories(
            (category_id,),
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def _reorder_entities(
        self,
        model: type[CatalogCategory] | type[CatalogProduct],
        entity_ids: Sequence[int],
        *,
        entity_type: str,
        action: str,
        actor_telegram_id: int | None,
        actor_user_id: int | None,
    ) -> bool:
        async with self._sessions.begin() as session:
            all_rows = list(
                (
                    await session.scalars(
                        select(model)
                        .where(model.bot_id == self._bot_id)
                        .order_by(model.sort_order, model.id)
                    )
                ).all()
            )
            by_id = {row.id: row for row in all_rows}
            if any(entity_id not in by_id for entity_id in entity_ids):
                return False

            target_ids = set(entity_ids)
            reordered_iter = iter(by_id[entity_id] for entity_id in entity_ids)
            new_global = [next(reordered_iter) if row.id in target_ids else row for row in all_rows]

            slots = [row.sort_order for row in all_rows]
            for index in range(1, len(slots)):
                if slots[index] <= slots[index - 1]:
                    slots[index] = slots[index - 1] + 1
            if slots and slots[-1] > 2**31 - 1:
                slots = list(range(len(all_rows)))

            for row, new_order in zip(new_global, slots, strict=True):
                if row.sort_order != new_order:
                    row.sort_order = new_order
                    session.add(
                        CatalogAdminAudit(
                            bot_id=self._bot_id,
                            actor_telegram_id=actor_telegram_id,
                            actor_user_id=actor_user_id,
                            action=action,
                            entity_type=entity_type,
                            entity_id=row.id,
                        )
                    )
        return True

    async def _set_entities_visibility(
        self,
        model: type[CatalogCategory] | type[CatalogProduct],
        entity_ids: Sequence[int],
        *,
        is_visible: bool,
        entity_type: str,
        action: str,
        actor_telegram_id: int | None,
        actor_user_id: int | None,
    ) -> bool:
        async with self._sessions.begin() as session:
            rows = list(
                (
                    await session.scalars(
                        select(model).where(model.bot_id == self._bot_id, model.id.in_(entity_ids))
                    )
                ).all()
            )
            if len(rows) != len(entity_ids):
                return False
            for row in rows:
                if row.is_visible != is_visible:
                    row.is_visible = is_visible
                    session.add(
                        CatalogAdminAudit(
                            bot_id=self._bot_id,
                            actor_telegram_id=actor_telegram_id,
                            actor_user_id=actor_user_id,
                            action=action,
                            entity_type=entity_type,
                            entity_id=row.id,
                        )
                    )
        return True

    async def reorder_categories(
        self,
        category_ids: Sequence[int],
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> bool:
        return await self._reorder_entities(
            CatalogCategory,
            category_ids,
            entity_type="category",
            action=CategoryOperation.REORDER.value,
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def set_categories_visibility(
        self,
        category_ids: Sequence[int],
        *,
        is_visible: bool,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> bool:
        action = CategoryOperation.PUBLISH.value if is_visible else CategoryOperation.HIDE.value
        return await self._set_entities_visibility(
            CatalogCategory,
            category_ids,
            is_visible=is_visible,
            entity_type="category",
            action=action,
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def delete_categories(
        self,
        category_ids: Sequence[int],
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> CategoryDeleteResult:
        return await self._cascade_delete_categories(
            category_ids,
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def get_admin_product_page(
        self,
        *,
        offset: int,
        limit: int,
        is_visible: bool | None,
        category_id: int | None = None,
        source_id: int | None = None,
        stock: str = "all",
        query: str = "",
    ) -> tuple[list[ProductAdminRow], int, dict[str, int]]:
        filters = [CatalogProduct.bot_id == self._bot_id]
        if category_id is not None:
            filters.append(CatalogProduct.category_id == category_id)
        if source_id is not None:
            filters.append(CatalogProduct.source_id == source_id)
        if stock == "in_stock":
            filters.append(_in_stock(self._bot_id))
        elif stock == "out_of_stock":
            filters.append(~_in_stock(self._bot_id))
        pattern = _like_pattern(query)
        if pattern is not None:
            filters.append(
                or_(
                    CatalogProduct.name_en.ilike(pattern, escape="\\"),
                    CatalogProduct.name_vi.ilike(pattern, escape="\\"),
                    CatalogProduct.description_en.ilike(pattern, escape="\\"),
                    CatalogProduct.description_vi.ilike(pattern, escape="\\"),
                )
            )

        statement = (
            select(
                CatalogProduct,
                CatalogCategory.name_en,
                CatalogCategory.name_vi,
                CatalogCategory.is_visible,
                SupplierSource.name,
            )
            .join(CatalogCategory, CatalogProduct.category_id == CatalogCategory.id)
            .outerjoin(SupplierSource, CatalogProduct.source_id == SupplierSource.id)
            .where(*filters)
        )
        counts_query = (
            select(
                func.count(CatalogProduct.id),
                func.coalesce(func.sum(case((CatalogProduct.is_visible.is_(True), 1), else_=0)), 0),
                func.coalesce(
                    func.sum(case((CatalogProduct.is_visible.is_(False), 1), else_=0)), 0
                ),
            )
            .select_from(CatalogProduct)
            .where(*filters)
        )
        if is_visible is not None:
            statement = statement.where(CatalogProduct.is_visible.is_(is_visible))

        page = (
            statement.order_by(CatalogProduct.sort_order, CatalogProduct.id)
            .offset(offset)
            .limit(limit)
        )
        async with self._sessions() as session:
            all_count, published_count, hidden_count = (await session.execute(counts_query)).one()
            rows = (await session.execute(page)).all()
            items = [
                ProductAdminRow(product, cat_en, cat_vi, bool(cat_vis), source_name)
                for product, cat_en, cat_vi, cat_vis, source_name in rows
            ]
            total, counts = _status_counts(all_count, published_count, hidden_count, is_visible)
            return items, total, counts

    async def get_admin_product(self, product_id: int) -> ProductAdminRow | None:
        statement = (
            select(
                CatalogProduct,
                CatalogCategory.name_en,
                CatalogCategory.name_vi,
                CatalogCategory.is_visible,
                SupplierSource.name,
            )
            .join(CatalogCategory, CatalogProduct.category_id == CatalogCategory.id)
            .outerjoin(SupplierSource, CatalogProduct.source_id == SupplierSource.id)
            .where(CatalogProduct.bot_id == self._bot_id, CatalogProduct.id == product_id)
        )
        async with self._sessions() as session:
            row = (await session.execute(statement)).one_or_none()
            if row is None:
                return None
            product, cat_en, cat_vi, cat_vis, source_name = row
            return ProductAdminRow(product, cat_en, cat_vi, bool(cat_vis), source_name)

    async def save_product(
        self,
        change: ProductChange,
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> tuple[ProductSaveStatus, int | None]:
        values = dict(change.values())
        async with self._sessions.begin() as session:
            if change.operation in {ProductOperation.CREATE, ProductOperation.EDIT}:
                category = await session.scalar(
                    select(CatalogCategory).where(
                        CatalogCategory.bot_id == self._bot_id,
                        CatalogCategory.id == values["category_id"],
                    )
                )
                if category is None:
                    return ProductSaveStatus.CATEGORY_NOT_FOUND, None
            if change.operation == ProductOperation.CREATE:
                values.setdefault("pricing_mode", "manual")
                if values.get("fulfillment_mode") == "supplier":
                    return ProductSaveStatus.INVALID_FULFILLMENT_MODE, None
                values.setdefault("fulfillment_mode", "unconfigured")
                product = CatalogProduct(bot_id=self._bot_id, **values)
                session.add(product)
                await session.flush()
            else:
                if change.product_id is None:
                    return ProductSaveStatus.NOT_FOUND, None
                product = await session.scalar(
                    select(CatalogProduct).where(
                        CatalogProduct.bot_id == self._bot_id,
                        CatalogProduct.id == change.product_id,
                    )
                )
                if product is None:
                    return ProductSaveStatus.NOT_FOUND, None
                if change.operation == ProductOperation.EDIT:
                    if product.source_id is not None:
                        if "fulfillment_mode" in values:
                            values["fulfillment_mode"] = "supplier"
                    else:
                        requested_mode = values.get("fulfillment_mode")
                        if requested_mode == "supplier":
                            return ProductSaveStatus.INVALID_FULFILLMENT_MODE, None
                        if (
                            requested_mode is not None
                            and requested_mode != product.fulfillment_mode
                        ):
                            has_reserved = await session.scalar(
                                select(InventoryItem.id)
                                .where(
                                    InventoryItem.bot_id == self._bot_id,
                                    InventoryItem.product_id == product.id,
                                    InventoryItem.status == "reserved",
                                )
                                .limit(1)
                            )
                            has_active_order = await session.scalar(
                                select(Order.id)
                                .where(
                                    Order.bot_id == self._bot_id,
                                    Order.product_id_snapshot == product.id,
                                    Order.status.in_(("pending", "processing")),
                                )
                                .limit(1)
                            )
                            if has_reserved is not None or has_active_order is not None:
                                return ProductSaveStatus.FULFILLMENT_LOCKED, None
                    if (
                        product.source_id is not None
                        and values["category_id"] != product.category_id
                    ):
                        values["category_locked"] = True
                    target_pricing_mode = values.get("pricing_mode", product.pricing_mode)
                    if target_pricing_mode == "markup" and product.source_price_vnd is not None:
                        setting = await session.get(BotSetting, self._bot_id)
                        markup_percent = setting.markup_percent if setting is not None else None
                        values["price_vnd"] = calculate_reseller_price_vnd(
                            product.source_price_vnd, markup_percent
                        )
                if all(getattr(product, key) == value for key, value in values.items()):
                    return ProductSaveStatus.SAVED, product.id
                for key, value in values.items():
                    setattr(product, key, value)
            product_id = product.id
            session.add(
                CatalogAdminAudit(
                    bot_id=self._bot_id,
                    actor_telegram_id=actor_telegram_id,
                    actor_user_id=actor_user_id,
                    action=change.operation.value,
                    entity_type="product",
                    entity_id=product_id,
                )
            )
        return ProductSaveStatus.SAVED, product_id

    async def delete_product(
        self,
        product_id: int,
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> ProductDeleteResult:
        try:
            async with self._sessions.begin() as session:
                product = await session.scalar(
                    select(CatalogProduct).where(
                        CatalogProduct.bot_id == self._bot_id, CatalogProduct.id == product_id
                    )
                )
                if product is None:
                    return ProductDeleteResult.NOT_FOUND
                if await self._products_have_store_data(session, (product_id,)):
                    return ProductDeleteResult.HAS_STORE_DATA
                await session.delete(product)
                await session.flush()
                session.add(
                    CatalogAdminAudit(
                        bot_id=self._bot_id,
                        actor_telegram_id=actor_telegram_id,
                        actor_user_id=actor_user_id,
                        action=ProductOperation.DELETE.value,
                        entity_type="product",
                        entity_id=product_id,
                    )
                )
        except IntegrityError:
            return ProductDeleteResult.HAS_STORE_DATA
        return ProductDeleteResult.DELETED

    async def reorder_products(
        self,
        product_ids: Sequence[int],
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> bool:
        return await self._reorder_entities(
            CatalogProduct,
            product_ids,
            entity_type="product",
            action=ProductOperation.REORDER.value,
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def set_products_visibility(
        self,
        product_ids: Sequence[int],
        *,
        is_visible: bool,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> bool:
        action = ProductOperation.PUBLISH.value if is_visible else ProductOperation.HIDE.value
        return await self._set_entities_visibility(
            CatalogProduct,
            product_ids,
            is_visible=is_visible,
            entity_type="product",
            action=action,
            actor_telegram_id=actor_telegram_id,
            actor_user_id=actor_user_id,
        )

    async def delete_products(
        self,
        product_ids: Sequence[int],
        *,
        actor_telegram_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> ProductDeleteResult:
        try:
            async with self._sessions.begin() as session:
                products = list(
                    (
                        await session.scalars(
                            select(CatalogProduct).where(
                                CatalogProduct.bot_id == self._bot_id,
                                CatalogProduct.id.in_(product_ids),
                            )
                        )
                    ).all()
                )
                if len(products) != len(product_ids):
                    return ProductDeleteResult.NOT_FOUND
                if await self._products_have_store_data(session, product_ids):
                    return ProductDeleteResult.HAS_STORE_DATA
                for product in products:
                    await session.delete(product)
                await session.flush()
                for product in products:
                    session.add(
                        CatalogAdminAudit(
                            bot_id=self._bot_id,
                            actor_telegram_id=actor_telegram_id,
                            actor_user_id=actor_user_id,
                            action=ProductOperation.DELETE.value,
                            entity_type="product",
                            entity_id=product.id,
                        )
                    )
        except IntegrityError:
            return ProductDeleteResult.HAS_STORE_DATA
        return ProductDeleteResult.DELETED

    async def list_products(
        self, category_id: int, *, offset: int, limit: int, hide_out_of_stock: bool = False
    ) -> Sequence[CatalogProduct]:
        statement = (
            select(CatalogProduct)
            .join(CatalogCategory)
            .where(
                CatalogProduct.bot_id == self._bot_id,
                CatalogCategory.bot_id == self._bot_id,
                CatalogProduct.category_id == category_id,
                CatalogProduct.is_visible,
                CatalogCategory.is_visible,
            )
            .order_by(CatalogProduct.sort_order, CatalogProduct.id)
        )
        if hide_out_of_stock:
            statement = statement.where(_in_stock(self._bot_id))
        statement = statement.offset(offset).limit(limit)
        async with self._sessions() as session:
            products = list((await session.scalars(statement)).all())
            inv_ids = [p.id for p in products if p.fulfillment_mode == "inventory"]
            if inv_ids:
                counts = await available_counts_by_product(session, self._bot_id, inv_ids)
                for product in products:
                    if product.fulfillment_mode == "inventory":
                        session.expunge(product)
                        product.stock_quantity = counts.get(product.id, 0)
            return products

    async def get_product(
        self, product_id: int, *, hide_out_of_stock: bool = False
    ) -> CatalogProduct | None:
        statement = (
            select(CatalogProduct)
            .join(CatalogCategory)
            .where(
                CatalogProduct.bot_id == self._bot_id,
                CatalogCategory.bot_id == self._bot_id,
                CatalogProduct.id == product_id,
                CatalogProduct.is_visible,
                CatalogCategory.is_visible,
            )
        )
        if hide_out_of_stock:
            statement = statement.where(_in_stock(self._bot_id))
        async with self._sessions() as session:
            product = await session.scalar(statement)
            if product is not None and product.fulfillment_mode == "inventory":
                count = await available_count(session, self._bot_id, product.id)
                session.expunge(product)
                product.stock_quantity = count
            return product
