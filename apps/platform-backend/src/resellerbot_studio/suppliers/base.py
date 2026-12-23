import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

_SENSITIVE_QUERY_KEYS: frozenset[str] = frozenset(
    {"key", "api_key", "apikey", "buyer_key", "token", "access_token", "secret"}
)
_URL_QUERY_RE = re.compile(r"https?://[^\s\"'<>]+")
_ONE = Decimal("1")
_SANITIZER_FILTER_NAME = "resellerbot_studio_redact_secret_url"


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


PurchaseResultStatus = Literal["fulfilled", "accepted", "rejected", "unknown"]


@dataclass(frozen=True)
class PurchaseRequest:
    idempotency_key: str
    external_product_id: str
    quantity: int
    product_type: str = "account"
    answers: dict[str, Any] | None = None


@dataclass(frozen=True)
class PurchaseResult:
    status: PurchaseResultStatus
    external_order_code: str | None = None
    fulfillment_status: str | None = None
    actual_cost_amount: str | None = None
    actual_cost_currency: str | None = None
    actual_cost_vnd: int | None = None
    delivered_items: tuple[str, ...] = ()
    delivered_quantity: int = 0
    bonus_quantity: int = 0
    error_code: str | None = None
    retry_after: int | None = None
    message: str = ""


@dataclass(frozen=True)
class OrderLookupResult:
    found: bool
    external_order_code: str | None = None
    order_status: str | None = None
    fulfillment_status: str | None = None
    actual_cost_amount: str | None = None
    actual_cost_currency: str | None = None
    actual_cost_vnd: int | None = None
    error_code: str | None = None


class SupplierAdapter(Protocol):
    supports_purchase: bool

    async def fetch_balance(self) -> SupplierBalance: ...

    async def list_products(self) -> list[ExternalSupplierProduct]: ...

    async def test_connection(self) -> SupplierBalance: ...

    async def purchase(self, request: PurchaseRequest) -> PurchaseResult: ...

    async def lookup_order(self, order_code: str) -> OrderLookupResult: ...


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


def decimal_to_vnd_amount(
    amount: str | Decimal | int,
    currency: str,
    *,
    usd_to_vnd_rate: int,
    minimum: int = 0,
) -> int:
    """Convert a supplier monetary amount into integer VND using exact Decimal ROUND_HALF_UP."""
    if isinstance(amount, bool) or isinstance(amount, float):
        raise ValueError("amount must be a Decimal, int, or numeric string, not float or bool.")
    if isinstance(amount, Decimal):
        dec = amount
    elif isinstance(amount, int):
        dec = Decimal(amount)
    elif isinstance(amount, str):
        raw = amount.strip()
        if not raw:
            raise ValueError("amount must not be empty.")
        try:
            dec = Decimal(raw)
        except InvalidOperation:
            raise ValueError(f"Invalid decimal amount: {amount!r}.") from None
    else:
        raise ValueError("amount must be a Decimal, int, or numeric string.")

    if not dec.is_finite() or dec < 0:
        raise ValueError("amount must be a finite non-negative number.")
    if isinstance(usd_to_vnd_rate, bool) or usd_to_vnd_rate <= 0:
        raise ValueError("usd_to_vnd_rate must be a positive integer.")

    curr = str(currency or "").strip().upper()
    if curr == "VND":
        converted = int(dec.quantize(_ONE, rounding=ROUND_HALF_UP))
    elif curr == "USD":
        converted = int((dec * Decimal(usd_to_vnd_rate)).quantize(_ONE, rounding=ROUND_HALF_UP))
    else:
        raise ValueError(f"Unsupported supplier currency: {currency!r}.")
    return max(int(minimum), converted)


def sanitize_url_for_logs(url: str) -> str:
    """Strip sensitive query parameters (e.g. ?key=...) from a URL before logging."""
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return "<invalid-url>"
    if not parts.query:
        return str(url)
    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _SENSITIVE_QUERY_KEYS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))


def _redact_urls_in_text(value: str) -> str:
    return _URL_QUERY_RE.sub(lambda match: sanitize_url_for_logs(match.group(0)), value)


class _RedactSecretUrlFilter(logging.Filter):
    name = _SANITIZER_FILTER_NAME

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and "?" in record.msg:
            record.msg = _redact_urls_in_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    _redact_urls_in_text(str(arg))
                    if isinstance(arg, (str, httpx.URL)) and "?" in str(arg)
                    else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (
                        _redact_urls_in_text(str(v))
                        if isinstance(v, (str, httpx.URL)) and "?" in str(v)
                        else v
                    )
                    for k, v in record.args.items()
                }
        return True


def install_httpx_log_sanitizer() -> None:
    """Ensure httpx/httpcore loggers never leak secret query parameters such as ?key=..."""
    httpx_logger = logging.getLogger("httpx")
    if httpx_logger.level < logging.WARNING:
        httpx_logger.setLevel(logging.WARNING)
    for logger_name in ("httpx", "httpcore"):
        target = logging.getLogger(logger_name)
        if not any(getattr(f, "name", None) == _SANITIZER_FILTER_NAME for f in target.filters):
            target.addFilter(_RedactSecretUrlFilter())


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
