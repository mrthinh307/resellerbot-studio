from dataclasses import dataclass
from typing import Any, Protocol


class SupplierError(Exception):
    """Base error raised by external supplier adapters."""

    code: str = "supplier_error"

    def __init__(
        self,
        message: str = "Supplier request failed.",
        *,
        code: str | None = None,
        status_code: int | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.status_code = status_code
        self.retry_after = retry_after


class SupplierAuthError(SupplierError):
    code: str = "supplier_auth_failed"


class SupplierRateLimitError(SupplierError):
    code: str = "supplier_rate_limited"

    def __init__(
        self,
        message: str = "Supplier API rate limit exceeded.",
        *,
        status_code: int | None = 429,
        retry_after: int = 12,
    ) -> None:
        super().__init__(
            message,
            code=self.code,
            status_code=status_code,
            retry_after=max(1, int(retry_after)),
        )


class SupplierNetworkError(SupplierError):
    code: str = "supplier_unreachable"


class SupplierUnsupportedError(SupplierError):
    code: str = "supplier_provider_unsupported"


@dataclass(frozen=True)
class ExternalSupplierProduct:
    external_id: str
    name: str
    description: str
    product_type: str
    source_price_vnd: int
    stock_quantity: int | None
    sold_count: int | None = None
    purchase_requirements: dict[str, Any] | None = None


@dataclass(frozen=True)
class SupplierBalance:
    balance_vnd: int
    raw_balance: float
    currency: str
    updated_at: str | None = None


class SupplierAdapter(Protocol):
    async def fetch_balance(self) -> SupplierBalance: ...

    async def list_products(self) -> list[ExternalSupplierProduct]: ...

    async def test_connection(self) -> SupplierBalance: ...
