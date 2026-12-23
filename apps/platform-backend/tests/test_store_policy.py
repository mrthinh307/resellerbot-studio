import logging
from decimal import Decimal
from unittest import TestCase

from resellerbot_studio.store.money import (
    INT64_MAX,
    QUOTE_TTL_SECONDS,
    MoneyQuote,
    MoneyValidationError,
    format_money_display,
    normalize_base_currency,
    quote,
    vnd_from_decimal_amount,
)
from resellerbot_studio.store.requirements import (
    InvalidRequirementAnswerError,
    UnsupportedRequirementsError,
    mask_requirement_answers,
    normalize_requirements,
    validate_requirement_answers,
)
from resellerbot_studio.store.scope import (
    InvalidStoreScopeError,
    StoreModuleDisabledError,
    StoreScope,
    is_store_module_enabled,
    require_store_module,
)


class StoreScopeTests(TestCase):
    def test_valid_scope_is_frozen_and_preserves_fields(self) -> None:
        scope = StoreScope(bot_id=1, tenant_id=2, actor_kind="customer", actor_id="123456")
        self.assertEqual(scope.bot_id, 1)
        self.assertEqual(scope.tenant_id, 2)
        self.assertEqual(scope.actor_kind, "customer")
        self.assertEqual(scope.actor_id, "123456")
        with self.assertRaises(AttributeError):
            scope.bot_id = 3  # type: ignore[misc]

    def test_scope_rejects_invalid_ids_and_actor(self) -> None:
        for bad_id in (True, False, 0, -1, INT64_MAX + 1, "1", None, 1.5):
            with self.subTest(bot_id=bad_id):
                with self.assertRaises(InvalidStoreScopeError):
                    StoreScope(bot_id=bad_id, tenant_id=1, actor_kind="customer")  # type: ignore[arg-type]
            with self.subTest(tenant_id=bad_id):
                with self.assertRaises(InvalidStoreScopeError):
                    StoreScope(bot_id=1, tenant_id=bad_id, actor_kind="customer")  # type: ignore[arg-type]

        with self.assertRaises(InvalidStoreScopeError):
            StoreScope(bot_id=1, tenant_id=1, actor_kind="hacker")  # type: ignore[arg-type]

        with self.assertRaises(InvalidStoreScopeError):
            StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="   ")

        with self.assertRaises(InvalidStoreScopeError):
            StoreScope(bot_id=1, tenant_id=1, actor_kind="admin_web", actor_id="x" * 65)

    def test_require_store_module(self) -> None:
        self.assertTrue(is_store_module_enabled(["store"]))
        self.assertFalse(is_store_module_enabled([]))
        self.assertFalse(is_store_module_enabled(["crm"]))
        self.assertFalse(is_store_module_enabled(None))

        require_store_module(("core", "store"))
        with self.assertRaises(StoreModuleDisabledError) as ctx:
            require_store_module(["crm"])
        self.assertEqual(ctx.exception.code, "store_module_disabled")


class StoreMoneyTests(TestCase):
    def test_quote_ttl_and_int64_max(self) -> None:
        self.assertEqual(QUOTE_TTL_SECONDS, 600)
        self.assertEqual(INT64_MAX, 2**63 - 1)

    def test_normalize_base_currency_warns_on_unknown_legacy_values(self) -> None:
        self.assertEqual(normalize_base_currency("locale_default"), "locale_default")
        self.assertEqual(normalize_base_currency("usd_only"), "usd_only")
        with self.assertLogs("resellerbot_studio.store.money", level=logging.WARNING) as logs:
            self.assertEqual(normalize_base_currency("EUR"), "locale_default")
        self.assertTrue(any("EUR" in message for message in logs.output))

    def test_quote_locale_default_and_usd_only(self) -> None:
        q_vi = quote(
            unit_price_vnd=25_000,
            quantity=3,
            language="vi",
            base_currency="locale_default",
            rate=25_000,
        )
        self.assertIsInstance(q_vi, MoneyQuote)
        self.assertEqual(q_vi.total_vnd, 75_000)
        self.assertEqual(q_vi.display_currency, "VND")
        self.assertEqual(q_vi.display_amount, "75000")
        self.assertEqual(q_vi.formatted_vnd, "75.000 VND")
        self.assertEqual(q_vi.formatted_display, "75.000 VND")

        q_en = quote(
            unit_price_vnd=25_000,
            quantity=3,
            language="en",
            base_currency="locale_default",
            rate=25_000,
        )
        self.assertEqual(q_en.display_currency, "USD")
        self.assertEqual(q_en.display_amount, "3.00")
        self.assertEqual(q_en.formatted_vnd, "75,000 VND")
        self.assertEqual(q_en.formatted_display, "$3.00 (75,000 VND)")

        q_usd_vi = quote(
            unit_price_vnd=25_000,
            quantity=1,
            language="vi",
            base_currency="usd_only",
            rate=25_000,
        )
        self.assertEqual(q_usd_vi.display_currency, "USD")
        self.assertEqual(q_usd_vi.display_amount, "1.00")
        self.assertEqual(q_usd_vi.formatted_display, "$1.00 (25.000 VND)")

    def test_usd_is_computed_once_on_total_not_unit(self) -> None:
        # 100 VND / 25,000 = 0.004 -> rounds to 0.00 individually, but 3 * 100 = 300 -> 0.012 -> $0.01
        q = quote(
            unit_price_vnd=100,
            quantity=3,
            language="en",
            base_currency="locale_default",
            rate=25_000,
        )
        self.assertEqual(q.total_vnd, 300)
        self.assertEqual(q.display_amount, "0.01")
        self.assertEqual(q.formatted_display, "$0.01 (300 VND)")

    def test_never_displays_zero_usd_for_positive_vnd(self) -> None:
        q = quote(
            unit_price_vnd=1,
            quantity=1,
            language="en",
            base_currency="usd_only",
            rate=25_000,
        )
        self.assertEqual(q.display_amount, "<0.01")
        self.assertNotIn("$0.00", q.formatted_display)
        self.assertNotIn("0.00 USD", q.formatted_display)
        self.assertIn("< $0.01", q.formatted_display)
        self.assertIn("1 VND", q.formatted_display)

        formatted = format_money_display(10, "en", "locale_default", 25_000)
        self.assertNotIn("$0.00", formatted)
        self.assertIn("< $0.01", formatted)
        self.assertIn("10 VND", formatted)

        # Zero balance can display $0.00 cleanly
        zero_formatted = format_money_display(0, "en", "usd_only", 25_000)
        self.assertIn("0 VND", zero_formatted)

    def test_quote_variant_price_override(self) -> None:
        q = quote(
            unit_price_vnd=10_000,
            quantity=2,
            language="vi",
            base_currency="locale_default",
            rate=25_000,
            variant_price_vnd=30_000,
        )
        self.assertEqual(q.unit_price_vnd, 30_000)
        self.assertEqual(q.total_vnd, 60_000)

        q_free_vi = quote(
            unit_price_vnd=0,
            quantity=2,
            language="vi",
            base_currency="locale_default",
            rate=25_000,
        )
        self.assertEqual(q_free_vi.total_vnd, 0)
        self.assertEqual(q_free_vi.formatted_display, "0 VND")
        q_free_en = quote(
            unit_price_vnd=10_000,
            quantity=1,
            language="en",
            base_currency="usd_only",
            rate=25_000,
            variant_price_vnd=0,
        )
        self.assertEqual(q_free_en.total_vnd, 0)
        self.assertEqual(q_free_en.display_amount, "0.00")

    def test_quote_rejects_invalid_inputs_and_overflow(self) -> None:
        invalid_cases = [
            dict(unit_price_vnd=True, quantity=1, rate=25_000),
            dict(unit_price_vnd=100.0, quantity=1, rate=25_000),
            dict(unit_price_vnd=-100, quantity=1, rate=25_000),
            dict(unit_price_vnd=100, quantity=0, rate=25_000),
            dict(unit_price_vnd=100, quantity=101, rate=25_000),
            dict(unit_price_vnd=100, quantity=True, rate=25_000),
            dict(unit_price_vnd=100, quantity=1, rate=0),
            dict(unit_price_vnd=100, quantity=1, rate=25_000.5),
            dict(unit_price_vnd=100, quantity=1, rate=True),
            dict(unit_price_vnd=INT64_MAX, quantity=2, rate=25_000),
            dict(unit_price_vnd=100, quantity=1, rate=25_000, variant_price_vnd=False),
            dict(unit_price_vnd=100, quantity=1, rate=25_000, variant_price_vnd=-1),
        ]
        for kwargs in invalid_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(MoneyValidationError):
                    quote(language="vi", base_currency="locale_default", **kwargs)  # type: ignore[arg-type]

    def test_vnd_from_decimal_amount(self) -> None:
        self.assertEqual(vnd_from_decimal_amount(Decimal("1.50"), "USD", 25_000), 37_500)
        self.assertEqual(vnd_from_decimal_amount("1.005", "USD", 25_000), 25_125)
        self.assertEqual(vnd_from_decimal_amount("10000.5", "VND", 25_000), 10_001)
        self.assertEqual(vnd_from_decimal_amount(50_000, "VND", 25_000), 50_000)

        for bad_amount in (1.5, True, False, Decimal("0"), Decimal("-1"), "NaN", "Infinity"):
            with self.subTest(amount=bad_amount):
                with self.assertRaises(MoneyValidationError):
                    vnd_from_decimal_amount(bad_amount, "USD", 25_000)  # type: ignore[arg-type]

        with self.assertRaises(MoneyValidationError):
            vnd_from_decimal_amount(Decimal("10"), "EUR", 25_000)


class StoreRequirementsTests(TestCase):
    def test_plain_product_requires_no_input(self) -> None:
        reqs = normalize_requirements("canboso_v2", "account", None)
        self.assertFalse(reqs.requires_input)
        self.assertEqual(reqs.fields, ())
        self.assertIsNone(reqs.quantity_fixed)
        self.assertEqual(validate_requirement_answers(reqs, {}, quantity=2), {})

    def test_slot_requires_email_and_fixed_quantity_one(self) -> None:
        reqs = normalize_requirements("canboso_v2", "slot", None)
        self.assertEqual(reqs.schema, "slot")
        self.assertEqual(reqs.quantity_fixed, 1)
        self.assertEqual([f.key for f in reqs.fields], ["customer_email"])

        validated = validate_requirement_answers(
            reqs, {"customer_email": "  Alice@Example.COM "}, quantity=1
        )
        self.assertEqual(validated, {"customer_email": "alice@example.com"})

        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(reqs, {"customer_email": "alice@example.com"}, quantity=2)

        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(reqs, {"customer_email": "not-an-email"}, quantity=1)

    def test_slot_chatgpt_business_validates_allowed_months(self) -> None:
        reqs = normalize_requirements(
            "canboso_v2",
            "slot_chatgpt_business",
            {"allowedMonths": [1, 3, 6], "quantityFixed": 1},
        )
        self.assertEqual(reqs.schema, "slot_chatgpt_business")
        self.assertEqual(reqs.quantity_fixed, 1)
        validated = validate_requirement_answers(
            reqs, {"customer_email": "bob@example.com", "slot_months": 3}, quantity=1
        )
        self.assertEqual(validated, {"customer_email": "bob@example.com", "slot_months": 3})

        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(
                reqs, {"customer_email": "bob@example.com", "slot_months": 12}, quantity=1
            )
        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(
                reqs, {"customer_email": "bob@example.com", "slot_months": True}, quantity=1
            )

    def test_upgrade_account_requires_unique_list_matching_quantity(self) -> None:
        reqs = normalize_requirements("canboso_v2", "upgrade_account", None)
        self.assertEqual(reqs.schema, "upgrade_account")
        validated = validate_requirement_answers(
            reqs, {"customer_accounts": ["user1@a.com", "USER2@b.com"]}, quantity=2
        )
        self.assertEqual(validated, {"customer_accounts": ["user1@a.com", "USER2@b.com"]})

        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(reqs, {"customer_accounts": ["user1@a.com"]}, quantity=2)

        with self.assertRaises(InvalidRequirementAnswerError):
            validate_requirement_answers(
                reqs, {"customer_accounts": ["user1@a.com", "USER1@A.COM"]}, quantity=2
            )

    def test_internal_source_upgrade_flags_normalize_cleanly(self) -> None:
        reqs = normalize_requirements(
            "internal_source_v1",
            "upgrade_account",
            {
                "is_upgrade_account": True,
                "requires_customer_email": True,
                "fields": ["email"],
            },
        )
        self.assertEqual(reqs.schema, "upgrade_account")
        self.assertEqual([f.key for f in reqs.fields], ["customer_accounts"])

    def test_canboso_camelcase_requirements_normalize_cleanly(self) -> None:
        # type='account', {}
        plain = normalize_requirements("canboso_v2", "account", {})
        self.assertEqual(plain.schema, "none")
        self.assertFalse(plain.requires_input)

        # type='upgrade_account', {"customerAccounts": true}
        upgrade = normalize_requirements(
            "canboso_v2", "upgrade_account", {"customerAccounts": True}
        )
        self.assertEqual(upgrade.schema, "upgrade_account")
        self.assertEqual([f.key for f in upgrade.fields], ["customer_accounts"])
        self.assertIsNone(upgrade.quantity_fixed)

        # type='slot', {"customerEmail": true, "quantityFixed": 1}
        slot = normalize_requirements(
            "canboso_v2", "slot", {"customerEmail": True, "quantityFixed": 1}
        )
        self.assertEqual(slot.schema, "slot")
        self.assertEqual([f.key for f in slot.fields], ["customer_email"])
        self.assertEqual(slot.quantity_fixed, 1)

        # type='admin_ultra_invite', {"customerEmail": true}
        invite = normalize_requirements("canboso_v2", "admin_ultra_invite", {"customerEmail": True})
        self.assertEqual(invite.schema, "fields")
        self.assertEqual([f.key for f in invite.fields], ["customer_email"])
        self.assertIsNone(invite.quantity_fixed)

        # slotMonths boolean flag accepted; non-boolean rejected
        slot_months = normalize_requirements(
            "canboso_v2",
            "slot_chatgpt_business",
            {"customerEmail": True, "slotMonths": True, "allowedMonths": [1, 3]},
        )
        self.assertEqual(slot_months.schema, "slot_chatgpt_business")
        with self.assertRaises(UnsupportedRequirementsError):
            normalize_requirements("canboso_v2", "slot", {"customerEmail": "yes"})
        with self.assertRaises(UnsupportedRequirementsError):
            normalize_requirements("canboso_v2", "upgrade_account", {"customerAccounts": 1})

    def test_unknown_schema_and_sensitive_fields_rejected(self) -> None:
        with self.assertRaises(UnsupportedRequirementsError) as ctx:
            normalize_requirements("canboso_v2", "account", {"unknownKey": True})
        self.assertEqual(ctx.exception.code, "unsupported_purchase_requirements")

        for secret_field in (
            "password",
            "account_pass",
            "otp",
            "recovery_code",
            "api_token",
            "secret",
            "2fa_code",
            "pin",
        ):
            with self.subTest(field=secret_field):
                with self.assertRaises(UnsupportedRequirementsError):
                    normalize_requirements("canboso_v2", "account", {"fields": [secret_field]})
                with self.assertRaises(UnsupportedRequirementsError):
                    normalize_requirements("canboso_v2", "account", {secret_field: True})

    def test_explicit_fields_schema_and_masking(self) -> None:
        reqs = normalize_requirements(
            "custom",
            "service",
            {"fields": ["email", "phone", "target"]},
        )
        validated = validate_requirement_answers(
            reqs,
            {
                "email": "alice@example.com",
                "phone": "+84 912 345 678",
                "target": "my_workspace_handle",
            },
            quantity=1,
        )
        masked = mask_requirement_answers(
            {
                **validated,
                "customer_accounts": ["user1@example.com"],
                "slot_months": 3,
                "password": "should_never_be_shown",
            }
        )
        self.assertNotIn("alice@example.com", masked["email"])
        self.assertIn("***", masked["email"])
        self.assertNotIn("912 345 678", masked["phone"])
        self.assertTrue(masked["phone"].endswith("678"))
        self.assertEqual(masked["slot_months"], 3)
        self.assertNotIn("user1@example.com", masked["customer_accounts"][0])
        self.assertEqual(masked["password"], "[REDACTED]")
