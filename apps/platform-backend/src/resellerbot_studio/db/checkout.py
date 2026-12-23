import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.db.inventory import (
    InventoryInsufficientError,
    available_count,
    reserve_items,
)
from resellerbot_studio.db.models import (
    BotInstance,
    BotSetting,
    CatalogCategory,
    CatalogProduct,
    CheckoutSession,
    InventoryItem,
    Order,
    SupplierPurchase,
    SupplierSource,
    WalletTopup,
    WalletTransaction,
)
from resellerbot_studio.db.store_audit import record_store_audit
from resellerbot_studio.db.store_jobs import enqueue
from resellerbot_studio.db.wallets import (
    InsufficientBalanceError,
    WalletError,
    get_balance,
    get_or_create_wallet,
    lock_bot_for_store,
    post_entry,
)
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.money import (
    MAX_QUANTITY,
    QUOTE_TTL_SECONDS,
    MoneyValidationError,
    quote,
)
from resellerbot_studio.store.requirements import (
    InvalidRequirementAnswerError,
    PurchaseRequirements,
    RequirementField,
    UnsupportedRequirementsError,
    mask_requirement_answers,
    normalize_requirements,
    validate_requirement_answers,
)
from resellerbot_studio.store.scope import INT64_MAX, StoreScope, is_store_module_enabled
from resellerbot_studio.store.topups import TopupError, TopupInstructions, create_topup_in_session

DEFAULT_PURCHASE_SUPPORTED_PROVIDERS: frozenset[str] = frozenset({"canboso_v2"})
_ORDER_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_ORDER_CODE_LENGTH = 10
_MAX_ORDER_CODE_RETRIES = 16


class CheckoutError(Exception):
    """Domain error for checkout draft and atomic wallet purchase operations."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


@dataclass(frozen=True)
class CheckoutDraft:
    id: int
    bot_id: int
    confirmation_id: str
    telegram_user_id: int
    chat_id: int
    prompt_message_id: int | None
    step: str
    product_id: int
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    quantity: int
    quantity_fixed: int | None
    requirements: PurchaseRequirements
    answered_fields: tuple[str, ...]
    masked_answers: dict[str, Any]
    unit_price_vnd: int
    total_vnd: int
    base_currency: str
    exchange_rate: int
    display_currency: str
    display_amount: str
    quote_version: int
    language: str
    payment_channel: str
    status: str
    expires_at: datetime


@dataclass(frozen=True)
class OrderReceipt:
    order_id: int
    bot_id: int
    order_code: str
    confirmation_id: str
    telegram_user_id: int
    product_id: int
    product_name_vi: str
    product_name_en: str
    fulfillment_mode: str
    source_origin: str
    quantity: int
    unit_price_vnd: int
    total_vnd: int
    exchange_rate: int
    base_currency: str
    display_currency: str
    display_amount: str
    payment_channel: str
    status: str
    balance_after_vnd: int | None
    replayed: bool
    created_at: datetime


def generate_order_code() -> str:
    """Generate a human-readable order code excluding ambiguous characters (0/O/1/I)."""
    suffix = "".join(secrets.choice(_ORDER_CODE_ALPHABET) for _ in range(_ORDER_CODE_LENGTH))
    return f"ORD-{suffix}"


def _utc_now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_positive_int64(value: object, name: str, code: str = "invalid_request") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > INT64_MAX:
        raise CheckoutError(code, f"{name} must be a positive integer.")
    return value


def _normalize_language(language: str) -> str:
    return "en" if language == "en" else "vi"


def _check_bot_active_and_store(bot: BotInstance) -> None:
    if bot.status != "active":
        raise CheckoutError("bot_inactive", "Bot is not active.")
    if not is_store_module_enabled(bot.enabled_modules):
        raise CheckoutError("store_module_disabled", "The store module is not enabled.")


def _requirements_from_snapshot(data: dict[str, Any] | None) -> PurchaseRequirements:
    if not data:
        return PurchaseRequirements(schema="none", fields=(), quantity_fixed=None)
    fields: list[RequirementField] = []
    for raw_field in data.get("fields", ()):
        allowed_values = tuple(int(v) for v in raw_field.get("allowed_values", ()))
        fields.append(
            RequirementField(
                key=str(raw_field["key"]),
                kind=raw_field["kind"],
                required=bool(raw_field.get("required", True)),
                allowed_values=allowed_values,
            )
        )
    qty_fixed = data.get("quantity_fixed")
    return PurchaseRequirements(
        schema=str(data.get("schema", "none")),
        fields=tuple(fields),
        quantity_fixed=int(qty_fixed) if qty_fixed is not None else None,
    )


def _decrypt_answers(cipher: SecretCipher, encrypted: str | None) -> dict[str, Any]:
    if not encrypted:
        return {}
    try:
        loaded = json.loads(cipher.decrypt(encrypted))
    except (ValueError, TypeError) as exc:
        raise CheckoutError("invalid_requirement_answer", "Unable to read saved answers.") from exc
    if not isinstance(loaded, dict):
        raise CheckoutError("invalid_requirement_answer", "Saved answers payload is invalid.")
    return loaded


def _compute_step(reqs: PurchaseRequirements, answers: dict[str, Any]) -> str:
    for field in reqs.fields:
        if field.required and (field.key not in answers or answers[field.key] is None):
            return "requirements"
    return "confirm"


def _draft_from_row(
    row: CheckoutSession,
    *,
    fulfillment_mode: str,
    answers: dict[str, Any] | None = None,
) -> CheckoutDraft:
    reqs = _requirements_from_snapshot(row.requirements_json)
    safe_answers = answers or {}
    return CheckoutDraft(
        id=row.id,
        bot_id=row.bot_id,
        confirmation_id=row.confirmation_id,
        telegram_user_id=row.telegram_user_id,
        chat_id=row.chat_id,
        prompt_message_id=row.prompt_message_id,
        step=row.step,
        product_id=row.product_id_snapshot,
        product_name_vi=row.product_name_vi,
        product_name_en=row.product_name_en,
        fulfillment_mode=fulfillment_mode,
        quantity=row.quantity,
        quantity_fixed=reqs.quantity_fixed,
        requirements=reqs,
        answered_fields=tuple(sorted(safe_answers.keys())),
        masked_answers=mask_requirement_answers(safe_answers),
        unit_price_vnd=row.unit_price_vnd,
        total_vnd=row.total_vnd,
        base_currency=row.base_currency,
        exchange_rate=row.exchange_rate,
        display_currency=row.display_currency,
        display_amount=row.display_amount,
        quote_version=row.quote_version,
        language=row.language,
        payment_channel=row.payment_channel,
        status=row.status,
        expires_at=_as_utc(row.expires_at),
    )


def _receipt_from_order(
    order: Order, *, balance_after_vnd: int | None, replayed: bool
) -> OrderReceipt:
    return OrderReceipt(
        order_id=order.id,
        bot_id=order.bot_id,
        order_code=order.order_code,
        confirmation_id=order.confirmation_id,
        telegram_user_id=order.telegram_user_id,
        product_id=order.product_id_snapshot,
        product_name_vi=order.product_name_vi,
        product_name_en=order.product_name_en,
        fulfillment_mode=order.fulfillment_mode,
        source_origin=order.source_origin,
        quantity=order.quantity,
        unit_price_vnd=order.unit_price_vnd,
        total_vnd=order.total_vnd,
        exchange_rate=order.exchange_rate,
        base_currency=order.base_currency,
        display_currency=order.display_currency,
        display_amount=order.display_amount,
        payment_channel=order.payment_channel,
        status=order.status,
        balance_after_vnd=balance_after_vnd,
        replayed=replayed,
        created_at=_as_utc(order.created_at),
    )


async def _load_checkout_product(
    session: AsyncSession,
    bot_id: int,
    product_id: int,
    *,
    supported_providers: frozenset[str],
) -> tuple[CatalogProduct, SupplierSource | None, PurchaseRequirements]:
    product = await session.scalar(
        select(CatalogProduct)
        .join(CatalogCategory, CatalogProduct.category_id == CatalogCategory.id)
        .where(
            CatalogProduct.bot_id == bot_id,
            CatalogCategory.bot_id == bot_id,
            CatalogProduct.id == product_id,
            CatalogProduct.is_visible.is_(True),
            CatalogCategory.is_visible.is_(True),
        )
    )
    if product is None:
        raise CheckoutError("product_not_found", "Product is not available for purchase.")

    mode = product.fulfillment_mode
    if mode == "unconfigured":
        raise CheckoutError("product_unconfigured", "Product fulfillment is not configured.")

    source: SupplierSource | None = None
    if mode == "supplier":
        if product.source_id is None:
            raise CheckoutError("product_unconfigured", "Supplier product is detached.")
        source = await session.scalar(
            select(SupplierSource).where(
                SupplierSource.id == product.source_id,
                SupplierSource.bot_id == bot_id,
            )
        )
        if source is None or source.status != "connected":
            raise CheckoutError("supplier_unavailable", "Supplier source is unavailable.")
        if source.provider_type not in supported_providers:
            raise CheckoutError(
                "supplier_purchase_unsupported",
                f"Supplier provider {source.provider_type!r} does not support purchase.",
            )
    elif mode == "inventory":
        if product.source_id is not None:
            raise CheckoutError("product_unconfigured", "Invalid inventory product linkage.")
    elif mode != "manual":
        raise CheckoutError("product_unconfigured", f"Unsupported fulfillment mode: {mode!r}.")

    try:
        reqs = normalize_requirements(
            source.provider_type if source is not None else None,
            product.external_product_type,
            product.purchase_requirements,
        )
    except UnsupportedRequirementsError as exc:
        raise CheckoutError(exc.code, str(exc)) from None

    return product, source, reqs


async def _check_stock_available(
    session: AsyncSession, bot_id: int, product: CatalogProduct, quantity: int
) -> None:
    if product.fulfillment_mode == "inventory":
        avail = await available_count(session, bot_id, product.id)
        if avail < quantity:
            raise CheckoutError(
                "insufficient_inventory",
                f"Requested {quantity} items but only {avail} available.",
            )
    elif product.stock_quantity is not None and product.stock_quantity < quantity:
        raise CheckoutError("out_of_stock", "Product is out of stock.")


def _compute_quote(
    unit_price_vnd: int,
    quantity: int,
    language: str,
    base_currency: str,
    usd_to_vnd_rate: int,
):
    try:
        return quote(unit_price_vnd, quantity, language, base_currency, usd_to_vnd_rate)
    except MoneyValidationError as exc:
        raise CheckoutError("invalid_quote", str(exc)) from None


async def start_checkout(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    *,
    chat_id: int,
    product_id: int,
    language: str,
    usd_to_vnd_rate: int,
    initial_step: str | None = None,
    supported_providers: frozenset[str] = DEFAULT_PURCHASE_SUPPORTED_PROVIDERS,
    now: datetime | None = None,
) -> CheckoutDraft:
    """Create a fresh checkout draft for (bot_id, user_id), expiring any previous draft."""
    uid = _validate_positive_int64(user_id, "user_id")
    pid = _validate_positive_int64(product_id, "product_id")
    if isinstance(chat_id, bool) or not isinstance(chat_id, int):
        raise CheckoutError("invalid_request", "chat_id must be an integer.")
    lang = _normalize_language(language)
    current_time = _utc_now(now)
    expires_at = current_time + timedelta(seconds=QUOTE_TTL_SECONDS)

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None
        _check_bot_active_and_store(bot)

        setting = await session.get(BotSetting, scope.bot_id)
        base_currency = setting.base_currency if setting is not None else "locale_default"

        product, source, reqs = await _load_checkout_product(
            session, scope.bot_id, pid, supported_providers=supported_providers
        )
        initial_qty = reqs.quantity_fixed if reqs.quantity_fixed is not None else 1
        await _check_stock_available(session, scope.bot_id, product, initial_qty)

        money_quote = _compute_quote(
            product.price_vnd, initial_qty, lang, base_currency, usd_to_vnd_rate
        )

        # Invalidate any prior active draft for this customer on this bot.
        await session.execute(
            update(CheckoutSession)
            .where(
                CheckoutSession.bot_id == scope.bot_id,
                CheckoutSession.telegram_user_id == uid,
                CheckoutSession.status == "draft",
            )
            .values(status="expired", updated_at=current_time)
            .execution_options(synchronize_session=False)
        )

        if initial_step == "quantity":
            step = "quantity"
        elif initial_step == "smart":
            if reqs.schema in {"slot", "slot_chatgpt_business"} or (
                reqs.schema == "upgrade_account" and reqs.quantity_fixed is None
            ):
                step = "requirements"
            else:
                step = "quantity"
        else:
            step = _compute_step(reqs, {})

        row = CheckoutSession(
            bot_id=scope.bot_id,
            confirmation_id=secrets.token_urlsafe(24),
            telegram_user_id=uid,
            chat_id=chat_id,
            step=step,
            product_id_snapshot=product.id,
            product_name_vi=product.name_vi,
            product_name_en=product.name_en,
            quantity=initial_qty,
            variant_json={
                "fulfillment_mode": product.fulfillment_mode,
                "source_id": product.source_id,
                "provider_type": source.provider_type if source is not None else None,
            },
            requirements_json=reqs.to_dict(),
            answers_encrypted=None,
            unit_price_vnd=money_quote.unit_price_vnd,
            total_vnd=money_quote.total_vnd,
            base_currency=money_quote.base_currency,
            exchange_rate=money_quote.exchange_rate,
            display_currency=money_quote.display_currency,
            display_amount=money_quote.display_amount,
            quote_version=1,
            language=lang,
            payment_channel="wallet_vnd",
            status="draft",
            expires_at=expires_at,
        )
        session.add(row)
        await session.flush()
        return _draft_from_row(row, fulfillment_mode=product.fulfillment_mode, answers={})


async def _load_editable_draft(
    session: AsyncSession,
    scope: StoreScope,
    uid: int,
    confirmation_id: str,
    quote_version: int,
    now: datetime,
) -> CheckoutSession:
    row = await session.scalar(
        select(CheckoutSession).where(
            CheckoutSession.bot_id == scope.bot_id,
            CheckoutSession.confirmation_id == confirmation_id,
            CheckoutSession.telegram_user_id == uid,
        )
    )
    if row is None:
        raise CheckoutError("session_not_found", "Checkout session not found.")
    if row.status != "draft":
        raise CheckoutError("session_not_draft", "Checkout session is no longer active.")
    if _as_utc(row.expires_at) < now:
        raise CheckoutError("session_expired", "Checkout session has expired.")
    if isinstance(quote_version, bool) or row.quote_version != quote_version:
        raise CheckoutError("session_conflict", "Checkout quote is outdated.")
    return row


async def set_quantity(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    *,
    confirmation_id: str,
    quantity: int,
    quote_version: int,
    usd_to_vnd_rate: int,
    initial_step: str | None = None,
    supported_providers: frozenset[str] = DEFAULT_PURCHASE_SUPPORTED_PROVIDERS,
    now: datetime | None = None,
) -> CheckoutDraft:
    """Update draft quantity, recompute VND/display quote, and increment quote_version."""
    uid = _validate_positive_int64(user_id, "user_id")
    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or not (1 <= quantity <= MAX_QUANTITY)
    ):
        raise CheckoutError("invalid_quantity", f"Quantity must be between 1 and {MAX_QUANTITY}.")
    current_time = _utc_now(now)

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None
        _check_bot_active_and_store(bot)

        row = await _load_editable_draft(
            session, scope, uid, confirmation_id, quote_version, current_time
        )
        product, _, reqs = await _load_checkout_product(
            session,
            scope.bot_id,
            row.product_id_snapshot,
            supported_providers=supported_providers,
        )
        if reqs.quantity_fixed is not None and quantity != reqs.quantity_fixed:
            raise CheckoutError("invalid_quantity", f"Quantity is fixed at {reqs.quantity_fixed}.")
        await _check_stock_available(session, scope.bot_id, product, quantity)

        money_quote = _compute_quote(
            product.price_vnd, quantity, row.language, row.base_currency, usd_to_vnd_rate
        )
        row.quantity = money_quote.quantity
        row.unit_price_vnd = money_quote.unit_price_vnd
        row.total_vnd = money_quote.total_vnd
        row.base_currency = money_quote.base_currency
        row.exchange_rate = money_quote.exchange_rate
        row.display_currency = money_quote.display_currency
        row.display_amount = money_quote.display_amount
        row.payment_channel = "wallet_vnd"
        answers: dict[str, Any] = {}
        row.step = _compute_step(reqs, answers)
        row.quote_version += 1
        row.updated_at = current_time
        await session.flush()

        return _draft_from_row(row, fulfillment_mode=product.fulfillment_mode, answers=answers)


async def answer_requirement(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    user_id: int,
    *,
    confirmation_id: str,
    field_key: str,
    value: Any,
    quote_version: int,
    auto_quantity: bool = False,
    usd_to_vnd_rate: int | None = None,
    supported_providers: frozenset[str] = DEFAULT_PURCHASE_SUPPORTED_PROVIDERS,
    now: datetime | None = None,
) -> CheckoutDraft:
    """Validate and encrypt one purchase requirement answer inside a checkout draft."""
    uid = _validate_positive_int64(user_id, "user_id")
    current_time = _utc_now(now)

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None
        _check_bot_active_and_store(bot)

        row = await _load_editable_draft(
            session, scope, uid, confirmation_id, quote_version, current_time
        )
        reqs = _requirements_from_snapshot(row.requirements_json)
        target_field = next((f for f in reqs.fields if f.key == field_key), None)
        if target_field is None:
            raise CheckoutError("invalid_requirement_answer", f"Unknown field: {field_key!r}.")

        effective_quantity = row.quantity
        recomputed_quote = None
        if auto_quantity and target_field.kind == "account_list" and reqs.quantity_fixed is None:
            if not isinstance(value, (list, tuple)) or not value:
                raise CheckoutError(
                    "invalid_requirement_answer",
                    "Please enter at least one account.",
                )
            if len(value) > MAX_QUANTITY:
                raise CheckoutError(
                    "invalid_quantity",
                    f"Quantity must be between 1 and {MAX_QUANTITY}.",
                )
            effective_quantity = len(value)

        single_reqs = PurchaseRequirements(
            schema="fields", fields=(target_field,), quantity_fixed=reqs.quantity_fixed
        )
        try:
            validated = validate_requirement_answers(
                single_reqs, {field_key: value}, effective_quantity
            )
        except InvalidRequirementAnswerError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        if auto_quantity and target_field.kind == "account_list" and reqs.quantity_fixed is None:
            product, _, _ = await _load_checkout_product(
                session,
                scope.bot_id,
                row.product_id_snapshot,
                supported_providers=supported_providers,
            )
            await _check_stock_available(session, scope.bot_id, product, effective_quantity)
            recomputed_quote = _compute_quote(
                product.price_vnd,
                effective_quantity,
                row.language,
                row.base_currency,
                usd_to_vnd_rate or row.exchange_rate,
            )

        answers = _decrypt_answers(cipher, row.answers_encrypted)
        answers[field_key] = validated[field_key]
        row.answers_encrypted = cipher.encrypt(json.dumps(answers, ensure_ascii=False))
        if recomputed_quote is not None:
            row.quantity = recomputed_quote.quantity
            row.unit_price_vnd = recomputed_quote.unit_price_vnd
            row.total_vnd = recomputed_quote.total_vnd
            row.base_currency = recomputed_quote.base_currency
            row.exchange_rate = recomputed_quote.exchange_rate
            row.display_currency = recomputed_quote.display_currency
            row.display_amount = recomputed_quote.display_amount
        row.step = _compute_step(reqs, answers)
        row.quote_version += 1
        row.updated_at = current_time
        await session.flush()

        variant = row.variant_json or {}
        mode = str(variant.get("fulfillment_mode") or "unconfigured")
        return _draft_from_row(row, fulfillment_mode=mode, answers=answers)


async def cancel_checkout(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    confirmation_id: str,
) -> bool:
    """Cancel an active draft checkout session belonging to (bot_id, user_id)."""
    uid = _validate_positive_int64(user_id, "user_id")
    current_time = _utc_now()
    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None
        result = await session.execute(
            update(CheckoutSession)
            .where(
                CheckoutSession.bot_id == scope.bot_id,
                CheckoutSession.confirmation_id == confirmation_id,
                CheckoutSession.telegram_user_id == uid,
                CheckoutSession.status == "draft",
            )
            .values(status="cancelled", updated_at=current_time)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            await session.execute(
                update(WalletTopup)
                .where(
                    WalletTopup.bot_id == scope.bot_id,
                    WalletTopup.request_key == f"paynow:{confirmation_id}",
                    WalletTopup.telegram_user_id == uid,
                    WalletTopup.status == "pending",
                )
                .values(status="cancelled")
                .execution_options(synchronize_session=False)
            )
            return True
        return False


async def set_prompt_message_id(
    session_factory: async_sessionmaker[AsyncSession],
    scope: StoreScope,
    user_id: int,
    confirmation_id: str,
    message_id: int,
) -> bool:
    """Attach the Telegram prompt message ID to a customer's checkout session."""
    uid = _validate_positive_int64(user_id, "user_id")
    if isinstance(message_id, bool) or not isinstance(message_id, int):
        raise CheckoutError("invalid_request", "message_id must be an integer.")
    current_time = _utc_now()
    async with session_factory.begin() as session:
        try:
            await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None
        result = await session.execute(
            update(CheckoutSession)
            .where(
                CheckoutSession.bot_id == scope.bot_id,
                CheckoutSession.confirmation_id == confirmation_id,
                CheckoutSession.telegram_user_id == uid,
            )
            .values(prompt_message_id=message_id, updated_at=current_time)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1


async def prepare_pay_now_checkout(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    user_id: int,
    *,
    confirmation_id: str,
    usd_to_vnd_rate: int,
    supported_providers: frozenset[str] = DEFAULT_PURCHASE_SUPPORTED_PROVIDERS,
    now: datetime | None = None,
) -> TopupInstructions:
    """Create (or replay) a SePay transfer tied to a checkout draft and extend its TTL."""
    del usd_to_vnd_rate
    uid = _validate_positive_int64(user_id, "user_id")
    current_time = _utc_now(now)

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        _check_bot_active_and_store(bot)
        row = await session.scalar(
            select(CheckoutSession).where(
                CheckoutSession.bot_id == scope.bot_id,
                CheckoutSession.confirmation_id == confirmation_id,
                CheckoutSession.telegram_user_id == uid,
            )
        )
        if row is None:
            raise CheckoutError("session_not_found", "Checkout session not found.")
        if row.status != "draft":
            raise CheckoutError("session_not_draft", "Checkout session is no longer active.")
        if _as_utc(row.expires_at) < current_time:
            raise CheckoutError("session_expired", "Checkout session has expired.")

        product, source, reqs = await _load_checkout_product(
            session,
            scope.bot_id,
            row.product_id_snapshot,
            supported_providers=supported_providers,
        )
        if int(product.price_vnd) != int(row.unit_price_vnd):
            raise CheckoutError("price_changed", "Product price changed before payment.")
        variant = row.variant_json or {}
        if variant.get("fulfillment_mode") != product.fulfillment_mode or variant.get(
            "source_id"
        ) != (source.id if source is not None else None):
            raise CheckoutError("source_changed", "Product fulfillment source changed.")
        await _check_stock_available(session, scope.bot_id, product, row.quantity)

        answers = _decrypt_answers(cipher, row.answers_encrypted)
        try:
            validate_requirement_answers(reqs, answers, row.quantity)
        except InvalidRequirementAnswerError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        if int(row.total_vnd) <= 0:
            raise CheckoutError("invalid_amount", "Free orders do not require bank transfer.")

        request_key = f"paynow:{confirmation_id}"
        try:
            topup = await create_topup_in_session(
                session,
                scope,
                uid,
                expected_vnd=int(row.total_vnd),
                request_key=request_key,
                bot=bot,
                now=current_time,
            )
        except TopupError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        extended_expiry = topup.expires_at + timedelta(minutes=5)
        if extended_expiry > _as_utc(row.expires_at):
            row.expires_at = extended_expiry
            row.updated_at = current_time
        if topup.status == "pending":
            await enqueue(
                session,
                scope,
                kind="topup_expire",
                ref_id=str(topup.topup_id),
                dedup_key=f"topup_expire:{topup.topup_id}",
                available_at=topup.expires_at,
            )
        await session.flush()
        return topup


async def confirm_wallet_purchase(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    scope: StoreScope,
    user_id: int,
    *,
    confirmation_id: str,
    usd_to_vnd_rate: int,
    supported_providers: frozenset[str] = DEFAULT_PURCHASE_SUPPORTED_PROVIDERS,
    now: datetime | None = None,
) -> OrderReceipt:
    """Atomically confirm a checkout session, debit the VND wallet, reserve/enqueue, and audit."""
    uid = _validate_positive_int64(user_id, "user_id")
    if (
        isinstance(usd_to_vnd_rate, bool)
        or not isinstance(usd_to_vnd_rate, int)
        or usd_to_vnd_rate <= 0
    ):
        raise CheckoutError("invalid_quote", "usd_to_vnd_rate must be a positive integer.")
    current_time = _utc_now(now)

    async with session_factory.begin() as session:
        try:
            bot = await lock_bot_for_store(session, scope)
        except WalletError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        # FIRST: Idempotent replay check BEFORE expiry, balance, or stock checks.
        existing_order = await session.scalar(
            select(Order).where(
                Order.bot_id == scope.bot_id,
                Order.confirmation_id == confirmation_id,
            )
        )
        if existing_order is not None:
            if existing_order.telegram_user_id != uid:
                raise CheckoutError("session_not_found", "Checkout session not found.")
            balance_after = await session.scalar(
                select(WalletTransaction.balance_after_vnd).where(
                    WalletTransaction.bot_id == scope.bot_id,
                    WalletTransaction.idempotency_key == f"order:purchase:{existing_order.id}",
                )
            )
            return _receipt_from_order(
                existing_order,
                balance_after_vnd=int(balance_after) if balance_after is not None else None,
                replayed=True,
            )

        cs = await session.scalar(
            select(CheckoutSession).where(
                CheckoutSession.bot_id == scope.bot_id,
                CheckoutSession.confirmation_id == confirmation_id,
            )
        )
        if cs is None or cs.telegram_user_id != uid:
            raise CheckoutError("session_not_found", "Checkout session not found.")
        if cs.status != "draft":
            raise CheckoutError("session_not_draft", "Checkout session is no longer active.")
        if _as_utc(cs.expires_at) < current_time:
            raise CheckoutError("session_expired", "Checkout session has expired.")

        _check_bot_active_and_store(bot)

        product, source, reqs = await _load_checkout_product(
            session,
            scope.bot_id,
            cs.product_id_snapshot,
            supported_providers=supported_providers,
        )

        variant = cs.variant_json or {}
        if (
            variant.get("source_id") != product.source_id
            or variant.get("fulfillment_mode") != product.fulfillment_mode
        ):
            raise CheckoutError("source_changed", "Product fulfillment configuration changed.")
        if cs.unit_price_vnd != product.price_vnd:
            raise CheckoutError("price_changed", "Product price changed since quote.")
        if (cs.requirements_json or {}) != reqs.to_dict():
            raise CheckoutError("requirements_changed", "Product requirements changed.")

        answers = _decrypt_answers(cipher, cs.answers_encrypted)
        try:
            validate_requirement_answers(reqs, answers, cs.quantity)
        except InvalidRequirementAnswerError as exc:
            raise CheckoutError(exc.code, str(exc)) from None

        mode = product.fulfillment_mode
        if mode != "inventory":
            await _check_stock_available(session, scope.bot_id, product, cs.quantity)

        total_vnd = product.price_vnd * cs.quantity
        if total_vnd != cs.total_vnd:
            raise CheckoutError("price_changed", "Order total mismatch.")

        expected_cost_vnd: int | None
        if mode == "supplier":
            expected_cost_vnd = (
                product.source_price_vnd * cs.quantity
                if product.source_price_vnd is not None
                else None
            )
        elif mode == "manual":
            expected_cost_vnd = (
                product.unit_cost_vnd * cs.quantity if product.unit_cost_vnd is not None else None
            )
        else:
            expected_cost_vnd = None

        # Ensure wallet exists BEFORE inserting Order to satisfy fk_orders_wallet.
        await get_or_create_wallet(session, scope, uid)

        order: Order | None = None
        for _ in range(_MAX_ORDER_CODE_RETRIES):
            order_code = generate_order_code()
            try:
                async with session.begin_nested():
                    candidate = Order(
                        bot_id=scope.bot_id,
                        order_code=order_code,
                        confirmation_id=confirmation_id,
                        telegram_user_id=uid,
                        product_id_snapshot=product.id,
                        product_name_vi=product.name_vi,
                        product_name_en=product.name_en,
                        fulfillment_mode=mode,
                        source_origin="supplier" if mode == "supplier" else "own",
                        source_provider=source.provider_type if source is not None else None,
                        source_id_snapshot=product.source_id,
                        source_id=product.source_id if mode == "supplier" else None,
                        external_product_id=product.external_product_id,
                        quantity=cs.quantity,
                        unit_price_vnd=cs.unit_price_vnd,
                        total_vnd=total_vnd,
                        expected_cost_vnd=expected_cost_vnd,
                        actual_cost_vnd=None,
                        recovered_cost_vnd=0,
                        profit_vnd=None,
                        exchange_rate=cs.exchange_rate,
                        base_currency=cs.base_currency,
                        display_currency=cs.display_currency,
                        display_amount=cs.display_amount,
                        payment_channel="wallet_vnd",
                        locale=cs.language,
                        requirements_snapshot=reqs.to_dict(),
                        answers_encrypted=cs.answers_encrypted,
                        delivery_status="pending",
                        delivery_parts_sent=0,
                        delivery_parts_total=cs.quantity if mode == "inventory" else 0,
                        status="pending",
                        paid_at=current_time,
                    )
                    session.add(candidate)
                    await session.flush()
                    order = candidate
                break
            except IntegrityError:
                continue
        if order is None:
            raise CheckoutError("order_code_exhausted", "Could not allocate a unique order code.")

        if total_vnd > 0:
            try:
                ledger_receipt = await post_entry(
                    session,
                    scope,
                    uid,
                    kind="purchase",
                    delta_vnd=-total_vnd,
                    idempotency_key=f"order:purchase:{order.id}",
                    ref_type="order",
                    ref_id=str(order.id),
                    actor_kind="customer",
                    actor_id=str(uid),
                    reason=order.order_code,
                )
            except InsufficientBalanceError:
                raise CheckoutError(
                    "insufficient_balance", "Insufficient wallet balance."
                ) from None
            balance_after_vnd = ledger_receipt.balance_after_vnd
        else:
            balance_after_vnd = await get_balance(session, scope, uid)

        if mode == "inventory":
            try:
                reserved_ids = await reserve_items(
                    session,
                    scope,
                    product_id=product.id,
                    order_id=order.id,
                    quantity=cs.quantity,
                )
            except InventoryInsufficientError as exc:
                raise CheckoutError(exc.code, str(exc)) from None

            costs = (
                await session.scalars(
                    select(InventoryItem.unit_cost_vnd).where(
                        InventoryItem.bot_id == scope.bot_id,
                        InventoryItem.id.in_(reserved_ids),
                    )
                )
            ).all()
            order.expected_cost_vnd = sum(int(c) for c in costs)
            await enqueue(
                session,
                scope,
                kind="inventory_deliver",
                ref_id=str(order.id),
                dedup_key=f"inventory_deliver:{order.id}",
            )
            await enqueue(
                session,
                scope,
                kind="telegram_notify_owner",
                ref_id=f"new:{order.id}",
                dedup_key=f"notify_owner:new:{order.id}",
            )
        elif mode == "supplier":
            assert source is not None
            fp_payload = json.dumps(
                [
                    scope.bot_id,
                    order.id,
                    product.source_id,
                    product.external_product_id,
                    cs.quantity,
                    total_vnd,
                ],
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
            session.add(
                SupplierPurchase(
                    bot_id=scope.bot_id,
                    order_id=order.id,
                    source_id=source.id,
                    provider_type=source.provider_type,
                    external_idempotency_key=f"bot{scope.bot_id}-ord{order.id}-sup",
                    source_config_version=1,
                    request_fingerprint=hashlib.sha256(fp_payload).hexdigest(),
                    status="pending",
                )
            )
            await enqueue(
                session,
                scope,
                kind="supplier_purchase",
                ref_id=str(order.id),
                dedup_key=f"supplier_purchase:{order.id}",
            )
            await enqueue(
                session,
                scope,
                kind="telegram_notify_owner",
                ref_id=f"new:{order.id}",
                dedup_key=f"notify_owner:new:{order.id}",
            )
        else:
            await enqueue(
                session,
                scope,
                kind="telegram_notify_owner",
                ref_id=f"manual_pending:{order.id}",
                dedup_key=f"notify_owner:manual_pending:{order.id}",
            )

        cs.status = "confirmed"
        cs.updated_at = current_time
        await session.execute(
            update(WalletTopup)
            .where(
                WalletTopup.bot_id == scope.bot_id,
                WalletTopup.request_key == f"paynow:{confirmation_id}",
                WalletTopup.telegram_user_id == uid,
                WalletTopup.status == "pending",
            )
            .values(status="cancelled")
            .execution_options(synchronize_session=False)
        )
        await record_store_audit(
            session,
            scope,
            action="order_created",
            entity_type="order",
            entity_id=str(order.id),
            reason_code=mode,
            delta_vnd=-total_vnd,
        )
        await session.flush()

        return _receipt_from_order(
            order,
            balance_after_vnd=balance_after_vnd,
            replayed=False,
        )


__all__ = [
    "DEFAULT_PURCHASE_SUPPORTED_PROVIDERS",
    "CheckoutDraft",
    "CheckoutError",
    "OrderReceipt",
    "answer_requirement",
    "cancel_checkout",
    "confirm_wallet_purchase",
    "generate_order_code",
    "set_prompt_message_id",
    "set_quantity",
    "start_checkout",
]
