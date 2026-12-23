from dataclasses import dataclass
from enum import StrEnum
from typing import TypedDict


class CategoryOperation(StrEnum):
    CREATE = "create"
    RENAME = "rename"
    EDIT = "edit"
    REORDER = "reorder"
    PUBLISH = "publish"
    HIDE = "hide"
    DELETE = "delete"


class ProductOperation(StrEnum):
    CREATE = "create"
    EDIT = "edit"
    REORDER = "reorder"
    PUBLISH = "publish"
    HIDE = "hide"
    DELETE = "delete"


def _bounded_text(value: str, *, minimum: int, maximum: int, error_message: str) -> str:
    text = value.strip()
    if not minimum <= len(text) <= maximum:
        raise ValueError(error_message)
    return text


def _bounded_int(
    value: int | str,
    *,
    minimum: int,
    maximum: int,
    max_digits: int,
    error_message: str,
) -> int:
    if isinstance(value, bool):
        raise ValueError(error_message)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = value.strip()
        if not (1 <= len(text) <= max_digits and text.isascii() and text.isdecimal()):
            raise ValueError(error_message)
        number = int(text)
    else:
        raise ValueError(error_message)
    if not minimum <= number <= maximum:
        raise ValueError(error_message)
    return number


def category_name(value: str) -> str:
    return _bounded_text(
        value, minimum=1, maximum=120, error_message="Invalid category name length"
    )


def category_sort_order(value: str) -> int:
    if not isinstance(value, str):
        raise ValueError("Invalid category sort order")
    return _bounded_int(
        value,
        minimum=0,
        maximum=2**31 - 1,
        max_digits=10,
        error_message="Invalid category sort order",
    )


def product_name(value: str) -> str:
    return _bounded_text(value, minimum=1, maximum=120, error_message="Invalid product name length")


def product_description(value: str) -> str:
    return _bounded_text(
        value, minimum=0, maximum=3000, error_message="Invalid product description length"
    )


def product_price_vnd(value: int | str) -> int:
    return _bounded_int(
        value,
        minimum=0,
        maximum=2**63 - 1,
        max_digits=19,
        error_message="Invalid product price",
    )


def product_sort_order(value: int | str) -> int:
    return _bounded_int(
        value,
        minimum=0,
        maximum=2**31 - 1,
        max_digits=10,
        error_message="Invalid product sort order",
    )


def product_stock_quantity(value: int | str) -> int:
    return _bounded_int(
        value,
        minimum=0,
        maximum=2**31 - 1,
        max_digits=10,
        error_message="Invalid stock quantity",
    )


FULFILLMENT_MODES: frozenset[str] = frozenset({"manual", "inventory", "unconfigured", "supplier"})


def product_unit_cost_vnd(value: int | str) -> int:
    return _bounded_int(
        value,
        minimum=0,
        maximum=2**63 - 1,
        max_digits=19,
        error_message="Invalid unit cost",
    )


class CategoryValues(TypedDict, total=False):
    name_vi: str
    name_en: str
    sort_order: int
    is_visible: bool


class ProductValues(TypedDict, total=False):
    category_id: int
    name_vi: str
    name_en: str
    description_vi: str
    description_en: str
    price_vnd: int
    sort_order: int
    is_visible: bool
    pricing_mode: str
    stock_quantity: int | None
    fulfillment_mode: str
    unit_cost_vnd: int | None


@dataclass(frozen=True)
class CategoryChange:
    operation: CategoryOperation
    category_id: int | None = None
    name_vi: str = ""
    name_en: str = ""
    sort_order: int = 0

    def values(self) -> CategoryValues:
        if self.operation in {CategoryOperation.CREATE, CategoryOperation.EDIT}:
            return {
                "name_vi": category_name(self.name_vi),
                "name_en": category_name(self.name_en),
                "sort_order": category_sort_order(str(self.sort_order)),
            }
        if self.operation == CategoryOperation.RENAME:
            return {"name_vi": category_name(self.name_vi), "name_en": category_name(self.name_en)}
        if self.operation == CategoryOperation.REORDER:
            return {"sort_order": category_sort_order(str(self.sort_order))}
        if self.operation in {CategoryOperation.PUBLISH, CategoryOperation.HIDE}:
            return {"is_visible": self.operation == CategoryOperation.PUBLISH}
        raise ValueError(f"Unsupported category change operation: {self.operation}")


@dataclass(frozen=True)
class ProductChange:
    operation: ProductOperation
    product_id: int | None = None
    category_id: int = 0
    name_vi: str = ""
    name_en: str = ""
    description_vi: str = ""
    description_en: str = ""
    price_vnd: int = 0
    sort_order: int = 0
    pricing_mode: str | None = None
    stock_quantity: int | None = None
    update_stock: bool = False
    fulfillment_mode: str | None = None
    unit_cost_vnd: int | None = None
    update_unit_cost: bool = False

    def values(self) -> ProductValues:
        if self.operation in {ProductOperation.CREATE, ProductOperation.EDIT}:
            values: ProductValues = {
                "category_id": _bounded_int(
                    self.category_id,
                    minimum=1,
                    maximum=2**63 - 1,
                    max_digits=19,
                    error_message="Invalid category ID",
                ),
                "name_vi": product_name(self.name_vi),
                "name_en": product_name(self.name_en),
                "description_vi": product_description(self.description_vi),
                "description_en": product_description(self.description_en),
                "price_vnd": product_price_vnd(self.price_vnd),
                "sort_order": product_sort_order(self.sort_order),
            }
            if self.pricing_mode is not None:
                if self.pricing_mode not in {"manual", "markup"}:
                    raise ValueError("Invalid pricing mode")
                values["pricing_mode"] = self.pricing_mode
            if self.update_stock:
                values["stock_quantity"] = (
                    None
                    if self.stock_quantity is None
                    else product_stock_quantity(self.stock_quantity)
                )
            if self.fulfillment_mode is not None:
                if self.fulfillment_mode not in FULFILLMENT_MODES:
                    raise ValueError("Invalid fulfillment mode")
                values["fulfillment_mode"] = self.fulfillment_mode
            if self.update_unit_cost:
                values["unit_cost_vnd"] = (
                    None
                    if self.unit_cost_vnd is None
                    else product_unit_cost_vnd(self.unit_cost_vnd)
                )
            return values
        if self.operation == ProductOperation.REORDER:
            return {"sort_order": product_sort_order(self.sort_order)}
        if self.operation in {ProductOperation.PUBLISH, ProductOperation.HIDE}:
            return {"is_visible": self.operation == ProductOperation.PUBLISH}
        raise ValueError(f"Unsupported product change operation: {self.operation}")
