import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

INT64_MAX = 2**63 - 1
QUOTE_TTL_SECONDS = 600
MAX_QUANTITY = 100

BaseCurrency = Literal["locale_default", "usd_only"]
DisplayCurrency = Literal["VND", "USD"]

_SUPPORTED_BASE_CURRENCIES: frozenset[str] = frozenset({"locale_default", "usd_only"})
_TWO_DP = Decimal("0.01")
_ONE = Decimal("1")
_logger = logging.getLogger(__name__)


class MoneyValidationError(ValueError):
    """Raised when monetary inputs, quantities, currencies, or exchange rates are invalid."""

    code = "invalid_money_value"


@dataclass(frozen=True)
class MoneyQuote:
    unit_price_vnd: int
    quantity: int
    total_vnd: int
    base_currency: BaseCurrency
    display_currency: DisplayCurrency
    exchange_rate: int
    display_amount: str
    formatted_display: str
    formatted_vnd: str


def _require_strict_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MoneyValidationError(f"{name} must be an integer.")
    return value


def _require_positive_int64(value: object, name: str) -> int:
    number = _require_strict_int(value, name)
    if number <= 0 or number > INT64_MAX:
        raise MoneyValidationError(f"{name} must be between 1 and {INT64_MAX}.")
    return number


def _require_non_negative_int64(value: object, name: str) -> int:
    number = _require_strict_int(value, name)
    if number < 0 or number > INT64_MAX:
        raise MoneyValidationError(f"{name} must be between 0 and {INT64_MAX}.")
    return number


def normalize_base_currency(value: object) -> BaseCurrency:
    if isinstance(value, str):
        candidate = value.strip().lower()
        if candidate in _SUPPORTED_BASE_CURRENCIES:
            return candidate  # type: ignore[return-value]
    _logger.warning(
        "Unknown base_currency %r; falling back to 'locale_default'.",
        value,
    )
    return "locale_default"


def resolve_display_currency(language: str, base_currency: str) -> DisplayCurrency:
    normalized = normalize_base_currency(base_currency)
    if normalized == "usd_only":
        return "USD"
    return "USD" if language == "en" else "VND"


def format_vnd(amount_vnd: int, language: str) -> str:
    number = _require_strict_int(amount_vnd, "amount_vnd")
    if abs(number) > INT64_MAX:
        raise MoneyValidationError("amount_vnd exceeds signed 64-bit integer range.")
    formatted = f"{number:,}"
    if language == "vi":
        return f"{formatted.replace(',', '.')} VND"
    return f"{formatted} VND"


def _compute_usd_display(amount_vnd: int, rate: int, formatted_vnd: str | None) -> tuple[str, str]:
    abs_vnd = abs(amount_vnd)
    usd_abs = (Decimal(abs_vnd) / Decimal(rate)).quantize(_TWO_DP, rounding=ROUND_HALF_UP)
    suffix = f" ({formatted_vnd})" if formatted_vnd else ""
    if abs_vnd > 0 and usd_abs < _TWO_DP:
        if amount_vnd < 0:
            return ">-0.01", f"> -$0.01{suffix}"
        return "<0.01", f"< $0.01{suffix}"
    if amount_vnd < 0:
        return f"-{usd_abs:.2f}", f"-${usd_abs:,.2f}{suffix}"
    return f"{usd_abs:.2f}", f"${usd_abs:,.2f}{suffix}"


def format_money_display(
    amount_vnd: int, language: str, base_currency: str, rate: int, *, compact: bool = False
) -> str:
    number = _require_strict_int(amount_vnd, "amount_vnd")
    if abs(number) > INT64_MAX:
        raise MoneyValidationError("amount_vnd exceeds signed 64-bit integer range.")
    exchange_rate = _require_positive_int64(rate, "rate")
    display_currency = resolve_display_currency(language, base_currency)
    if display_currency == "VND":
        if not compact:
            return format_vnd(number, language)
        if abs(number) < 1_000:
            return f"{number}đ"
        return f"{Decimal(number) / 1_000:f}k".replace(".", ",")
    formatted_vnd = None if compact else format_vnd(number, language)
    _, formatted_display = _compute_usd_display(number, exchange_rate, formatted_vnd)
    return formatted_display


def quote(
    unit_price_vnd: int,
    quantity: int,
    language: str,
    base_currency: str,
    rate: int,
    variant_price_vnd: int | None = None,
) -> MoneyQuote:
    base_price = _require_non_negative_int64(unit_price_vnd, "unit_price_vnd")
    qty = _require_strict_int(quantity, "quantity")
    if qty < 1 or qty > MAX_QUANTITY:
        raise MoneyValidationError(f"quantity must be between 1 and {MAX_QUANTITY}.")
    exchange_rate = _require_positive_int64(rate, "rate")

    if variant_price_vnd is not None:
        effective_unit = _require_non_negative_int64(variant_price_vnd, "variant_price_vnd")
    else:
        effective_unit = base_price

    total_vnd = effective_unit * qty
    if total_vnd < 0 or total_vnd > INT64_MAX:
        raise MoneyValidationError("total_vnd exceeds signed 64-bit integer range.")

    normalized_base = normalize_base_currency(base_currency)
    display_currency = resolve_display_currency(language, normalized_base)
    formatted_vnd = format_vnd(total_vnd, language)

    if display_currency == "VND":
        display_amount = str(total_vnd)
        formatted_display = formatted_vnd
    else:
        display_amount, formatted_display = _compute_usd_display(
            total_vnd, exchange_rate, formatted_vnd
        )

    return MoneyQuote(
        unit_price_vnd=effective_unit,
        quantity=qty,
        total_vnd=total_vnd,
        base_currency=normalized_base,
        display_currency=display_currency,
        exchange_rate=exchange_rate,
        display_amount=display_amount,
        formatted_display=formatted_display,
        formatted_vnd=formatted_vnd,
    )


def vnd_from_decimal_amount(amount: Decimal | str | int, currency: str, rate: int) -> int:
    if isinstance(amount, bool) or isinstance(amount, float):
        raise MoneyValidationError("amount must be a Decimal, integer, or numeric string.")
    if isinstance(amount, int):
        dec = Decimal(amount)
    elif isinstance(amount, Decimal):
        dec = amount
    elif isinstance(amount, str):
        raw = amount.strip()
        if not raw:
            raise MoneyValidationError("amount must not be empty.")
        try:
            dec = Decimal(raw)
        except InvalidOperation:
            raise MoneyValidationError(f"Invalid decimal amount: {amount!r}.") from None
    else:
        raise MoneyValidationError("amount must be a Decimal, integer, or numeric string.")

    if not dec.is_finite() or dec <= 0:
        raise MoneyValidationError("amount must be a positive finite number.")

    exchange_rate = _require_positive_int64(rate, "rate")
    if not isinstance(currency, str):
        raise MoneyValidationError("currency must be a string.")
    curr = currency.strip().upper()
    if curr == "VND":
        result = int(dec.quantize(_ONE, rounding=ROUND_HALF_UP))
    elif curr == "USD":
        result = int((dec * Decimal(exchange_rate)).quantize(_ONE, rounding=ROUND_HALF_UP))
    else:
        raise MoneyValidationError(f"Unsupported currency: {currency!r}.")

    if result <= 0 or result > INT64_MAX:
        raise MoneyValidationError("Converted VND amount must be between 1 and INT64_MAX.")
    return result
