import re
from dataclasses import dataclass
from typing import Any, Literal

from resellerbot_studio.store.money import MAX_QUANTITY

FieldKind = Literal["email", "phone", "target", "account_list", "slot_months"]

_SENSITIVE_TOKENS: frozenset[str] = frozenset(
    {"password", "pass", "passphrase", "otp", "recovery", "token", "secret", "2fa", "twofa", "pin"}
)
_SUPPORTED_FIELD_KEYS: dict[str, FieldKind] = {
    "email": "email",
    "phone": "phone",
    "target": "target",
    "customer_email": "email",
    "customer_accounts": "account_list",
    "slot_months": "slot_months",
}
_SUPPORTED_RAW_KEYS: frozenset[str] = frozenset(
    {
        "quantityFixed",
        "allowedMonths",
        "fields",
        "is_upgrade_account",
        "requires_customer_email",
        "customerEmail",
        "customerAccounts",
        "slotMonths",
    }
)
_BOOLEAN_RAW_KEYS: tuple[str, ...] = (
    "is_upgrade_account",
    "requires_customer_email",
    "customerEmail",
    "customerAccounts",
    "slotMonths",
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


class UnsupportedRequirementsError(ValueError):
    """Raised when supplier purchase requirements use unknown or sensitive fields."""

    def __init__(
        self,
        message: str = "Unsupported purchase requirements.",
        *,
        code: str = "unsupported_purchase_requirements",
    ) -> None:
        super().__init__(message)
        self.code = code


class InvalidRequirementAnswerError(ValueError):
    """Raised when customer-submitted requirement answers fail validation."""

    def __init__(
        self,
        message: str = "Invalid purchase requirement answer.",
        *,
        code: str = "invalid_requirement_answer",
    ) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class RequirementField:
    key: str
    kind: FieldKind
    required: bool = True
    allowed_values: tuple[int, ...] = ()


@dataclass(frozen=True)
class PurchaseRequirements:
    schema: str
    fields: tuple[RequirementField, ...]
    quantity_fixed: int | None = None

    @property
    def requires_input(self) -> bool:
        return bool(self.fields)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema": self.schema,
            "fields": [
                {
                    "key": field.key,
                    "kind": field.kind,
                    "required": field.required,
                    **(
                        {"allowed_values": list(field.allowed_values)}
                        if field.allowed_values
                        else {}
                    ),
                }
                for field in self.fields
            ],
        }
        if self.quantity_fixed is not None:
            payload["quantity_fixed"] = self.quantity_fixed
        return payload


def _is_sensitive_name(name: str) -> bool:
    expanded = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", name).lower()
    if "2fa" in expanded:
        return True
    tokens = [token for token in _TOKEN_SPLIT_RE.split(expanded) if token]
    return any(token in _SENSITIVE_TOKENS for token in tokens)


def _reject_sensitive_or_unknown_keys(raw: dict[str, Any]) -> None:
    for key in raw:
        if not isinstance(key, str):
            raise UnsupportedRequirementsError("Requirement keys must be strings.")
        if _is_sensitive_name(key):
            raise UnsupportedRequirementsError(f"Sensitive requirement field rejected: {key!r}.")
        if key not in _SUPPORTED_RAW_KEYS:
            raise UnsupportedRequirementsError(f"Unknown requirement key: {key!r}.")


def _parse_quantity_fixed(raw: dict[str, Any]) -> int | None:
    if "quantityFixed" not in raw or raw["quantityFixed"] is None:
        return None
    value = raw["quantityFixed"]
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= MAX_QUANTITY):
        raise UnsupportedRequirementsError("quantityFixed must be an integer in 1..100.")
    return value


def _parse_allowed_months(raw: dict[str, Any]) -> tuple[int, ...]:
    if "allowedMonths" not in raw or raw["allowedMonths"] is None:
        return ()
    value = raw["allowedMonths"]
    if not isinstance(value, (list, tuple)) or not value:
        raise UnsupportedRequirementsError("allowedMonths must be a non-empty list of integers.")
    months: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0 or item > 120:
            raise UnsupportedRequirementsError("allowedMonths values must be positive integers.")
        if item not in months:
            months.append(item)
    return tuple(months)


def _parse_field_key(entry: Any) -> tuple[str, bool]:
    if isinstance(entry, str):
        key = entry.strip()
        required = True
    elif isinstance(entry, dict):
        raw_key = entry.get("key") if "key" in entry else entry.get("name")
        if not isinstance(raw_key, str):
            raise UnsupportedRequirementsError("Field spec must include a string key.")
        key = raw_key.strip()
        required = bool(entry.get("required", True))
        extra_keys = set(entry) - {"key", "name", "type", "kind", "required", "label"}
        if extra_keys:
            raise UnsupportedRequirementsError(f"Unknown field spec keys: {sorted(extra_keys)!r}.")
    else:
        raise UnsupportedRequirementsError("Each field spec must be a string or dict.")

    if not key:
        raise UnsupportedRequirementsError("Field key cannot be empty.")
    if _is_sensitive_name(key):
        raise UnsupportedRequirementsError(f"Sensitive requirement field rejected: {key!r}.")
    if key not in _SUPPORTED_FIELD_KEYS:
        raise UnsupportedRequirementsError(f"Unsupported requirement field: {key!r}.")
    return key, required


def normalize_requirements(
    provider: str | None,
    product_type: str | None,
    raw: dict[str, Any] | None,
) -> PurchaseRequirements:
    del provider  # Reserved for provider-specific extensions.
    ptype = (product_type or "").strip().lower()
    if raw is not None and not isinstance(raw, dict):
        raise UnsupportedRequirementsError("purchase_requirements must be a dict or None.")

    data = raw or {}
    _reject_sensitive_or_unknown_keys(data)
    quantity_fixed = _parse_quantity_fixed(data)
    allowed_months = _parse_allowed_months(data)

    raw_fields = data.get("fields")
    parsed_fields: list[tuple[str, bool]] = []
    if raw_fields is not None:
        if not isinstance(raw_fields, (list, tuple)):
            raise UnsupportedRequirementsError("fields must be a list.")
        for entry in raw_fields:
            parsed_fields.append(_parse_field_key(entry))

    for flag_key in _BOOLEAN_RAW_KEYS:
        if flag_key in data and data[flag_key] is not None and not isinstance(data[flag_key], bool):
            raise UnsupportedRequirementsError(f"{flag_key} must be a boolean.")

    is_upgrade_flag = bool(data.get("is_upgrade_account") or data.get("customerAccounts"))
    requires_email_flag = bool(data.get("requires_customer_email") or data.get("customerEmail"))

    if ptype == "slot_chatgpt_business":
        if not allowed_months:
            raise UnsupportedRequirementsError(
                "slot_chatgpt_business requires positive allowedMonths."
            )
        if quantity_fixed is not None and quantity_fixed != 1:
            raise UnsupportedRequirementsError("slot_chatgpt_business requires quantityFixed=1.")
        return PurchaseRequirements(
            schema="slot_chatgpt_business",
            fields=(
                RequirementField(key="customer_email", kind="email", required=True),
                RequirementField(
                    key="slot_months",
                    kind="slot_months",
                    required=True,
                    allowed_values=allowed_months,
                ),
            ),
            quantity_fixed=1,
        )

    if ptype == "slot":
        if quantity_fixed is not None and quantity_fixed != 1:
            raise UnsupportedRequirementsError("slot requires quantityFixed=1.")
        return PurchaseRequirements(
            schema="slot",
            fields=(RequirementField(key="customer_email", kind="email", required=True),),
            quantity_fixed=1,
        )

    if ptype == "upgrade_account" or is_upgrade_flag:
        return PurchaseRequirements(
            schema="upgrade_account",
            fields=(RequirementField(key="customer_accounts", kind="account_list", required=True),),
            quantity_fixed=quantity_fixed,
        )

    if parsed_fields or requires_email_flag:
        fields: list[RequirementField] = []
        seen: set[str] = set()
        for key, required in parsed_fields:
            if key in seen:
                continue
            seen.add(key)
            kind = _SUPPORTED_FIELD_KEYS[key]
            fields.append(
                RequirementField(
                    key=key,
                    kind=kind,
                    required=required,
                    allowed_values=allowed_months if kind == "slot_months" else (),
                )
            )
        if requires_email_flag and "email" not in seen and "customer_email" not in seen:
            fields.append(RequirementField(key="customer_email", kind="email", required=True))
        for field in fields:
            if field.kind == "slot_months" and not field.allowed_values:
                raise UnsupportedRequirementsError("slot_months field requires allowedMonths.")
        return PurchaseRequirements(
            schema="fields",
            fields=tuple(fields),
            quantity_fixed=quantity_fixed,
        )

    return PurchaseRequirements(schema="none", fields=(), quantity_fixed=quantity_fixed)


def _validate_email(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise InvalidRequirementAnswerError(f"{key} must be an email string.")
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 254 or _CONTROL_CHAR_RE.search(cleaned):
        raise InvalidRequirementAnswerError(f"{key} must be a valid email.")
    if cleaned.count("@") != 1 or not _EMAIL_RE.match(cleaned):
        raise InvalidRequirementAnswerError(f"{key} must be a valid email.")
    return cleaned


def _validate_phone(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise InvalidRequirementAnswerError(f"{key} must be a phone string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 32 or _CONTROL_CHAR_RE.search(cleaned):
        raise InvalidRequirementAnswerError(f"{key} must be a valid phone number.")
    if not re.fullmatch(r"\+?[\d\s\-()]+", cleaned):
        raise InvalidRequirementAnswerError(f"{key} contains invalid phone characters.")
    digits = re.sub(r"\D", "", cleaned)
    if not (7 <= len(digits) <= 15):
        raise InvalidRequirementAnswerError(f"{key} must contain 7 to 15 digits.")
    return cleaned


def _validate_target(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise InvalidRequirementAnswerError(f"{key} must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 200 or _CONTROL_CHAR_RE.search(cleaned):
        raise InvalidRequirementAnswerError(f"{key} must be 1..200 printable characters.")
    return cleaned


def _validate_account_list(value: Any, key: str, quantity: int) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise InvalidRequirementAnswerError(f"{key} must be a list of accounts.")
    cleaned_items: list[str] = []
    seen_folded: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise InvalidRequirementAnswerError(f"{key} entries must be strings.")
        cleaned = item.strip()
        if not cleaned or len(cleaned) > 254 or _CONTROL_CHAR_RE.search(cleaned):
            raise InvalidRequirementAnswerError(f"{key} entries must be non-empty.")
        folded = cleaned.casefold()
        if folded in seen_folded:
            raise InvalidRequirementAnswerError(f"{key} entries must be unique.")
        seen_folded.add(folded)
        cleaned_items.append(cleaned)
    if len(cleaned_items) != quantity:
        raise InvalidRequirementAnswerError(
            f"{key} must contain exactly {quantity} unique account(s)."
        )
    return cleaned_items


def _validate_slot_months(value: Any, key: str, allowed: tuple[int, ...]) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidRequirementAnswerError(f"{key} must be an integer.")
    if value not in allowed:
        raise InvalidRequirementAnswerError(f"{key} must be one of {list(allowed)}.")
    return value


def validate_requirement_answers(
    reqs: PurchaseRequirements,
    answers: dict[str, Any] | None,
    quantity: int,
) -> dict[str, Any]:
    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or not (1 <= quantity <= MAX_QUANTITY)
    ):
        raise InvalidRequirementAnswerError(f"quantity must be between 1 and {MAX_QUANTITY}.")
    if reqs.quantity_fixed is not None and quantity != reqs.quantity_fixed:
        raise InvalidRequirementAnswerError(
            f"quantity must equal {reqs.quantity_fixed} for this product."
        )

    if answers is not None and not isinstance(answers, dict):
        raise InvalidRequirementAnswerError("answers must be a dict.")
    data = answers or {}

    allowed_keys = {field.key for field in reqs.fields}
    for key in data:
        if not isinstance(key, str) or _is_sensitive_name(key):
            raise InvalidRequirementAnswerError("Unexpected or sensitive answer field.")
        if key not in allowed_keys:
            raise InvalidRequirementAnswerError(f"Unexpected answer field: {key!r}.")

    validated: dict[str, Any] = {}
    for field in reqs.fields:
        if field.key not in data or data[field.key] is None:
            if field.required:
                raise InvalidRequirementAnswerError(f"Missing required field: {field.key!r}.")
            continue
        raw_value = data[field.key]
        if field.kind == "email":
            validated[field.key] = _validate_email(raw_value, field.key)
        elif field.kind == "phone":
            validated[field.key] = _validate_phone(raw_value, field.key)
        elif field.kind == "target":
            validated[field.key] = _validate_target(raw_value, field.key)
        elif field.kind == "account_list":
            validated[field.key] = _validate_account_list(raw_value, field.key, quantity)
        elif field.kind == "slot_months":
            validated[field.key] = _validate_slot_months(raw_value, field.key, field.allowed_values)
    return validated


def _mask_string(value: str) -> str:
    text = value.strip()
    if not text:
        return "***"
    if "@" in text:
        local, _, domain = text.partition("@")
        prefix = local[:2] if len(local) > 2 else local[:1]
        return f"{prefix}***@{domain}"
    digits = re.sub(r"\D", "", text)
    if digits and re.fullmatch(r"\+?[\d\s\-()]+", text) and len(digits) >= 4:
        return f"***{digits[-3:]}"
    if len(text) <= 3:
        return "***"
    return f"{text[:2]}***{text[-1]}"


def mask_requirement_answers(answers: dict[str, Any] | None) -> dict[str, Any]:
    if not answers:
        return {}
    masked: dict[str, Any] = {}
    for key, value in answers.items():
        if not isinstance(key, str) or _is_sensitive_name(key):
            masked[str(key)] = "[REDACTED]"
        elif isinstance(value, bool):
            masked[key] = value
        elif isinstance(value, int):
            masked[key] = value
        elif isinstance(value, str):
            masked[key] = _mask_string(value)
        elif isinstance(value, (list, tuple)):
            masked[key] = [
                _mask_string(item) if isinstance(item, str) else "[REDACTED]" for item in value
            ]
        else:
            masked[key] = "[REDACTED]"
    return masked
