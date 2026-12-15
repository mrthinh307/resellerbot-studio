def calculate_reseller_price_vnd(source_price_vnd: int, markup_percent: int | None) -> int:
    """Compute reseller VND price matching Admin Web calculateResellerPrice."""
    if source_price_vnd < 1:
        return 1
    if markup_percent is None or markup_percent < 0:
        return source_price_vnd + 10_000
    raw = source_price_vnd * (100 + markup_percent) / 100
    rounded = int((raw + 500) // 1000) * 1000
    return rounded if rounded > 0 else source_price_vnd
