import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx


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
    category_name: str | None = None
    category_path: tuple[str, ...] = ()
    category_icon: str | None = None
    sort_order: int = 0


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


def normalize_supplier_base_url(api_url: str, *, strip_suffixes: Sequence[str] = ()) -> str:
    """Validate an HTTP(S) supplier base URL and strip known documentation/prefix suffixes."""
    cleaned = api_url.strip().rstrip("/")
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        raise SupplierError("Invalid supplier API URL.", code="invalid_source_url") from None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc or not parts.hostname:
        raise SupplierError("Invalid supplier API URL.", code="invalid_source_url")
    path = parts.path.rstrip("/")
    lowered = path.lower()
    for suffix in strip_suffixes:
        if lowered.endswith(suffix):
            path = path[: -len(suffix)]
            break
    return f"{parts.scheme.lower()}://{parts.netloc}{path}"


def parse_supplier_number(value: Any) -> float | None:
    """Parse finite numeric values from JSON payloads without accepting booleans."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            number = float(stripped)
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def parse_retry_after(response: httpx.Response) -> int:
    """Extract Retry-After seconds from HTTP headers or JSON rateLimit payloads."""
    header = (response.headers.get("Retry-After") or "").strip()
    if header.isascii() and header.isdecimal():
        return max(1, int(header))
    try:
        payload = response.json()
    except ValueError:
        return 12
    if isinstance(payload, dict):
        rate_limit = payload.get("rateLimit")
        if isinstance(rate_limit, dict):
            retry = parse_supplier_number(rate_limit.get("retryAfter"))
            if retry is not None:
                return max(1, int(retry))
    return 12


def to_vnd_amount(amount: float, currency: str, *, usd_to_vnd_rate: int, minimum: int = 0) -> int:
    """Convert supplier currency amounts into integer VND."""
    if currency == "USD":
        converted = round(amount * usd_to_vnd_rate)
    else:
        converted = round(amount)
    return max(minimum, converted)


def validate_supplier_json_response(response: httpx.Response) -> dict[str, Any]:
    """Map HTTP status codes and JSON structure errors onto SupplierError subclasses."""
    if response.status_code in (401, 403):
        raise SupplierAuthError(
            "Supplier API authentication failed.",
            status_code=response.status_code,
        )
    if response.status_code == 429:
        raise SupplierRateLimitError(
            "Supplier API rate limit exceeded.",
            status_code=429,
            retry_after=parse_retry_after(response),
        )

    try:
        payload = response.json()
    except ValueError:
        raise SupplierError(
            "Invalid JSON response from supplier API.",
            status_code=response.status_code,
        ) from None

    if response.status_code >= 400:
        raise SupplierError(
            "Supplier API returned an error response.",
            status_code=response.status_code,
        )
    if not isinstance(payload, dict):
        raise SupplierError(
            "Supplier API returned an unexpected payload.",
            status_code=response.status_code,
        )
    if payload.get("success") is False:
        raise SupplierError(
            "Supplier API reported an unsuccessful response.",
            status_code=response.status_code,
        )
    return payload
