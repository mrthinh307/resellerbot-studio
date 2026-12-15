from collections.abc import Callable

from telebot_studio.config import load_usd_to_vnd_rate
from telebot_studio.suppliers.base import SupplierAdapter, SupplierUnsupportedError
from telebot_studio.suppliers.canboso import CanbosoV2Adapter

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
    raise SupplierUnsupportedError(f"Unsupported supplier provider: {provider_type}")
