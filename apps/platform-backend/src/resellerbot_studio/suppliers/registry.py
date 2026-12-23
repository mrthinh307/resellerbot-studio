from collections.abc import Callable

from resellerbot_studio.config import load_usd_to_vnd_rate
from resellerbot_studio.suppliers.base import (
    SupplierAdapter,
    SupplierBalance,
    SupplierError,
    SupplierRateLimitError,
    SupplierUnsupportedError,
)
from resellerbot_studio.suppliers.canboso import CanbosoV2Adapter
from resellerbot_studio.suppliers.internal_source import InternalSourceV1Adapter

SupplierAdapterFactory = Callable[[str, str, str], SupplierAdapter]


def default_supplier_adapter_factory(
    provider_type: str, api_url: str, api_key: str
) -> SupplierAdapter:
    if provider_type == "canboso_v2":
        return CanbosoV2Adapter(
            api_url,
            api_key,
            usd_to_vnd_rate=load_usd_to_vnd_rate(),
        )
    if provider_type == "internal_source_v1":
        return InternalSourceV1Adapter(
            api_url,
            api_key,
            usd_to_vnd_rate=load_usd_to_vnd_rate(),
        )
    raise SupplierUnsupportedError(f"Unsupported supplier provider: {provider_type}")


def provider_supports_purchase(provider_type: str) -> bool:
    """Return True only for supplier providers with a verified purchase contract."""
    return provider_type == "canboso_v2"


def candidate_providers_for_detection(api_url: str, api_key: str) -> list[str]:
    """Order candidate supplier providers using URL and API key heuristics."""
    lowered_url = api_url.lower()
    cleaned_key = api_key.strip()
    if "canboso" in lowered_url or cleaned_key.startswith("tgb_"):
        return ["canboso_v2", "internal_source_v1"]
    return ["internal_source_v1", "canboso_v2"]


async def detect_supplier_provider(
    api_url: str,
    api_key: str,
    *,
    adapter_factory: SupplierAdapterFactory = default_supplier_adapter_factory,
) -> tuple[str, SupplierBalance]:
    """Probe each candidate provider once and return the first working provider and balance."""
    for provider_type in candidate_providers_for_detection(api_url, api_key):
        adapter = adapter_factory(provider_type, api_url, api_key)
        try:
            balance = await adapter.test_connection()
        except SupplierRateLimitError:
            raise
        except SupplierError:
            continue
        return provider_type, balance
    raise SupplierError(
        "Could not detect supplier API format.",
        code="supplier_autodetect_failed",
        status_code=400,
    )
