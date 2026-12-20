from telebot_studio.suppliers.base import (
    ExternalSupplierProduct,
    SupplierAdapter,
    SupplierAuthError,
    SupplierBalance,
    SupplierError,
    SupplierNetworkError,
    SupplierRateLimitError,
    SupplierUnsupportedError,
)
from telebot_studio.suppliers.canboso import CanbosoV2Adapter
from telebot_studio.suppliers.grouping import (
    DIGITAL_AI_GROUPING_PRESET,
    CategoryGroupingConfig,
    CategoryGroupingRule,
    dump_grouping_config,
    match_grouping_rule,
    parse_grouping_config,
)
from telebot_studio.suppliers.internal_source import InternalSourceV1Adapter
from telebot_studio.suppliers.pricing import calculate_reseller_price_vnd
from telebot_studio.suppliers.registry import (
    SupplierAdapterFactory,
    candidate_providers_for_detection,
    default_supplier_adapter_factory,
    detect_supplier_provider,
)
from telebot_studio.suppliers.sync import (
    GroupingApplyResult,
    GroupingBucketSummary,
    GroupingPreviewResult,
    RestockEvent,
    SupplierSyncResult,
    SupplierSyncService,
)

__all__ = [
    "DIGITAL_AI_GROUPING_PRESET",
    "CanbosoV2Adapter",
    "CategoryGroupingConfig",
    "CategoryGroupingRule",
    "ExternalSupplierProduct",
    "GroupingApplyResult",
    "GroupingBucketSummary",
    "GroupingPreviewResult",
    "InternalSourceV1Adapter",
    "RestockEvent",
    "SupplierAdapter",
    "SupplierAdapterFactory",
    "SupplierAuthError",
    "SupplierBalance",
    "SupplierError",
    "SupplierNetworkError",
    "SupplierRateLimitError",
    "SupplierSyncResult",
    "SupplierSyncService",
    "SupplierUnsupportedError",
    "calculate_reseller_price_vnd",
    "candidate_providers_for_detection",
    "default_supplier_adapter_factory",
    "detect_supplier_provider",
    "dump_grouping_config",
    "match_grouping_rule",
    "parse_grouping_config",
]
