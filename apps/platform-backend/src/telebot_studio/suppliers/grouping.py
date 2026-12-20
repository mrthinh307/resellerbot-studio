import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, TypedDict

DEFAULT_FALLBACK_CATEGORY_VI = "📦 Sản phẩm khác"
DEFAULT_FALLBACK_CATEGORY_EN = "📦 Other Products"


class CategoryGroupingRuleDict(TypedDict):
    id: str
    category_name_vi: str
    category_name_en: str
    keywords: list[str]
    product_types: list[str]


class CategoryGroupingConfigDict(TypedDict):
    fallback_category_vi: str
    fallback_category_en: str
    rules: list[CategoryGroupingRuleDict]


@dataclass(frozen=True)
class CategoryGroupingRule:
    id: str
    category_name_vi: str
    category_name_en: str
    keywords: tuple[str, ...] = ()
    product_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class CategoryGroupingConfig:
    fallback_category_vi: str = DEFAULT_FALLBACK_CATEGORY_VI
    fallback_category_en: str = DEFAULT_FALLBACK_CATEGORY_EN
    rules: tuple[CategoryGroupingRule, ...] = ()


DIGITAL_AI_GROUPING_PRESET = CategoryGroupingConfig(
    fallback_category_vi=DEFAULT_FALLBACK_CATEGORY_VI,
    fallback_category_en=DEFAULT_FALLBACK_CATEGORY_EN,
    rules=(
        CategoryGroupingRule(
            id="api_gpt",
            category_name_vi="⚡ API-GPT",
            category_name_en="⚡ API-GPT",
            keywords=("api-gpt", "api gpt", "api codex", "token codex", "codex"),
        ),
        CategoryGroupingRule(
            id="muse_ai",
            category_name_vi="🎵 Muse AI",
            category_name_en="🎵 Muse AI",
            keywords=("muse ai", "api muse", "muse"),
        ),
        CategoryGroupingRule(
            id="antigravity",
            category_name_vi="🚀 Antigravity",
            category_name_en="🚀 Antigravity",
            keywords=("antigravity",),
        ),
        CategoryGroupingRule(
            id="gemini",
            category_name_vi="✨ Gemini",
            category_name_en="✨ Gemini",
            keywords=("gemini",),
        ),
        CategoryGroupingRule(
            id="veo3",
            category_name_vi="🎥 VEO3",
            category_name_en="🎥 VEO3",
            keywords=("veo3", "veo 3", "ultra x20", "vip ultra", "admin ultra", "slot ultra"),
        ),
        CategoryGroupingRule(
            id="chatgpt",
            category_name_vi="🤖 ChatGPT",
            category_name_en="🤖 ChatGPT",
            keywords=("chatgpt", "chat gpt", "openai", "gpt"),
        ),
        CategoryGroupingRule(
            id="claude",
            category_name_vi="🧠 Claude",
            category_name_en="🧠 Claude",
            keywords=("claude",),
        ),
        CategoryGroupingRule(
            id="grok",
            category_name_vi="🌌 Grok",
            category_name_en="🌌 Grok",
            keywords=("grok",),
        ),
        CategoryGroupingRule(
            id="kling",
            category_name_vi="🎞️ Kling",
            category_name_en="🎞️ Kling",
            keywords=("kling",),
        ),
        CategoryGroupingRule(
            id="elevenlabs",
            category_name_vi="🎙️ ElevenLabs",
            category_name_en="🎙️ ElevenLabs",
            keywords=("elevenlabs", "eleven labs"),
        ),
        CategoryGroupingRule(
            id="minimax",
            category_name_vi="🔊 Minimax",
            category_name_en="🔊 Minimax",
            keywords=("minimax", "hailuo"),
        ),
        CategoryGroupingRule(
            id="seedance",
            category_name_vi="💃 Seedance",
            category_name_en="💃 Seedance",
            keywords=("seedance",),
        ),
        CategoryGroupingRule(
            id="gamma",
            category_name_vi="📊 Gamma",
            category_name_en="📊 Gamma",
            keywords=("gamma",),
        ),
        CategoryGroupingRule(
            id="n8n_workflow",
            category_name_vi="⚙️ N8N Workflow",
            category_name_en="⚙️ N8N Workflow",
            keywords=("n8n",),
        ),
        CategoryGroupingRule(
            id="ai_assistant",
            category_name_vi="🤖 AI Assistant",
            category_name_en="🤖 AI Assistant",
            keywords=("ai assistant", "cursor", "perplexity", "copilot", "poe"),
        ),
        CategoryGroupingRule(
            id="prompt",
            category_name_vi="✏️ Prompt",
            category_name_en="✏️ Prompt",
            keywords=("prompt",),
        ),
        CategoryGroupingRule(
            id="gmail",
            category_name_vi="📧 Gmail",
            category_name_en="📧 Gmail",
            keywords=("gmail",),
        ),
        CategoryGroupingRule(
            id="hotmail",
            category_name_vi="📨 Hotmail",
            category_name_en="📨 Hotmail",
            keywords=("hotmail",),
        ),
        CategoryGroupingRule(
            id="outlook",
            category_name_vi="📬 Outlook",
            category_name_en="📬 Outlook",
            keywords=("outlook",),
        ),
        CategoryGroupingRule(
            id="google_one",
            category_name_vi="☁️ Google One",
            category_name_en="☁️ Google One",
            keywords=("google one", "gg one"),
        ),
        CategoryGroupingRule(
            id="icloud",
            category_name_vi="☁️ iCloud",
            category_name_en="☁️ iCloud",
            keywords=("icloud",),
        ),
        CategoryGroupingRule(
            id="apple",
            category_name_vi="🍎 Apple",
            category_name_en="🍎 Apple",
            keywords=("apple", "itunes", "app store"),
        ),
        CategoryGroupingRule(
            id="adobe",
            category_name_vi="🎨 Adobe",
            category_name_en="🎨 Adobe",
            keywords=("adobe", "photoshop", "lightroom", "premiere"),
        ),
        CategoryGroupingRule(
            id="canva",
            category_name_vi="🎨 Canva",
            category_name_en="🎨 Canva",
            keywords=("canva",),
        ),
        CategoryGroupingRule(
            id="capcut",
            category_name_vi="🎬 CapCut",
            category_name_en="🎬 CapCut",
            keywords=("capcut",),
        ),
        CategoryGroupingRule(
            id="figma",
            category_name_vi="📐 Figma",
            category_name_en="📐 Figma",
            keywords=("figma",),
        ),
        CategoryGroupingRule(
            id="freepik",
            category_name_vi="🖼️ Freepik",
            category_name_en="🖼️ Freepik",
            keywords=("freepik",),
        ),
        CategoryGroupingRule(
            id="autodesk",
            category_name_vi="🏗️ Autodesk",
            category_name_en="🏗️ Autodesk",
            keywords=("autodesk", "autocad"),
        ),
        CategoryGroupingRule(
            id="wink",
            category_name_vi="✨ Wink",
            category_name_en="✨ Wink",
            keywords=("wink",),
        ),
        CategoryGroupingRule(
            id="meitu",
            category_name_vi="📸 Meitu",
            category_name_en="📸 Meitu",
            keywords=("meitu",),
        ),
        CategoryGroupingRule(
            id="netflix",
            category_name_vi="🎬 Netflix",
            category_name_en="🎬 Netflix",
            keywords=("netflix",),
        ),
        CategoryGroupingRule(
            id="youtube",
            category_name_vi="▶️ YouTube",
            category_name_en="▶️ YouTube",
            keywords=("youtube", "ytb"),
        ),
        CategoryGroupingRule(
            id="spotify",
            category_name_vi="🎧 Spotify",
            category_name_en="🎧 Spotify",
            keywords=("spotify",),
        ),
        CategoryGroupingRule(
            id="fpt_play",
            category_name_vi="📺 FPT Play",
            category_name_en="📺 FPT Play",
            keywords=("fpt play", "fpt"),
        ),
        CategoryGroupingRule(
            id="vieon",
            category_name_vi="📺 VieON",
            category_name_en="📺 VieON",
            keywords=("vieon",),
        ),
        CategoryGroupingRule(
            id="tv360",
            category_name_vi="📺 TV360",
            category_name_en="📺 TV360",
            keywords=("tv360",),
        ),
        CategoryGroupingRule(
            id="tiktok",
            category_name_vi="🎵 TikTok",
            category_name_en="🎵 TikTok",
            keywords=("tiktok",),
        ),
        CategoryGroupingRule(
            id="locket",
            category_name_vi="💛 Locket",
            category_name_en="💛 Locket",
            keywords=("locket",),
        ),
        CategoryGroupingRule(
            id="facebook",
            category_name_vi="📘 Facebook",
            category_name_en="📘 Facebook",
            keywords=("facebook", "fb"),
        ),
        CategoryGroupingRule(
            id="telegram",
            category_name_vi="✈️ Telegram",
            category_name_en="✈️ Telegram",
            keywords=("telegram",),
        ),
        CategoryGroupingRule(
            id="zalo_group",
            category_name_vi="💬 Zalo Group",
            category_name_en="💬 Zalo Group",
            keywords=("zalo",),
        ),
        CategoryGroupingRule(
            id="discord",
            category_name_vi="🎮 Discord",
            category_name_en="🎮 Discord",
            keywords=("discord",),
        ),
        CategoryGroupingRule(
            id="x_twitter",
            category_name_vi="𝕏 X (Twitter)",
            category_name_en="𝕏 X (Twitter)",
            keywords=("twitter", "x(twitter)", "x premium"),
        ),
        CategoryGroupingRule(
            id="duolingo",
            category_name_vi="🦉 Duolingo",
            category_name_en="🦉 Duolingo",
            keywords=("duolingo",),
        ),
        CategoryGroupingRule(
            id="quizlet",
            category_name_vi="📚 Quizlet",
            category_name_en="📚 Quizlet",
            keywords=("quizlet",),
        ),
        CategoryGroupingRule(
            id="kahoot",
            category_name_vi="🎯 Kahoot",
            category_name_en="🎯 Kahoot",
            keywords=("kahoot",),
        ),
        CategoryGroupingRule(
            id="notion",
            category_name_vi="📝 Notion",
            category_name_en="📝 Notion",
            keywords=("notion",),
        ),
        CategoryGroupingRule(
            id="zoom",
            category_name_vi="📹 Zoom",
            category_name_en="📹 Zoom",
            keywords=("zoom",),
        ),
        CategoryGroupingRule(
            id="microsoft_office",
            category_name_vi="💼 Microsoft Office",
            category_name_en="💼 Microsoft Office",
            keywords=(
                "microsoft",
                "office 365",
                "office 2016",
                "office 2019",
                "office 2021",
                "office 2024",
                "key office",
            ),
        ),
        CategoryGroupingRule(
            id="windows",
            category_name_vi="🪟 Windows",
            category_name_en="🪟 Windows",
            keywords=("windows", "window 10", "window 11"),
        ),
        CategoryGroupingRule(
            id="kaspersky",
            category_name_vi="🛡️ Kaspersky",
            category_name_en="🛡️ Kaspersky",
            keywords=("kaspersky",),
        ),
        CategoryGroupingRule(
            id="hma_vpn",
            category_name_vi="🔒 HMA VPN",
            category_name_en="🔒 HMA VPN",
            keywords=("hma vpn", "hma"),
        ),
        CategoryGroupingRule(
            id="surfshark",
            category_name_vi="🦈 Surfshark",
            category_name_en="🦈 Surfshark",
            keywords=("surfshark",),
        ),
        CategoryGroupingRule(
            id="express_vpn",
            category_name_vi="🔐 ExpressVPN",
            category_name_en="🔐 ExpressVPN",
            keywords=("expressvpn", "express vpn"),
        ),
        CategoryGroupingRule(
            id="nord_vpn",
            category_name_vi="🛡️ NordVPN",
            category_name_en="🛡️ NordVPN",
            keywords=("nordvpn", "nord vpn"),
        ),
        CategoryGroupingRule(
            id="gpm_login",
            category_name_vi="🕵️ GPM Login",
            category_name_en="🕵️ GPM Login",
            keywords=("gpm login", "gpm"),
        ),
        CategoryGroupingRule(
            id="mb_bank",
            category_name_vi="🏦 MB Bank",
            category_name_en="🏦 MB Bank",
            keywords=("mb bank", "mbbank"),
        ),
        CategoryGroupingRule(
            id="coupon",
            category_name_vi="🎟️ Coupon",
            category_name_en="🎟️ Coupon",
            keywords=("coupon", "voucher", "mã giảm giá"),
        ),
        CategoryGroupingRule(
            id="api",
            category_name_vi="🔗 API",
            category_name_en="🔗 API",
            keywords=("api",),
        ),
        CategoryGroupingRule(
            id="key",
            category_name_vi="🔑 KEY",
            category_name_en="🔑 KEY",
            keywords=("redeem key", "license key", "key", "cdk"),
        ),
        CategoryGroupingRule(
            id="upgrade_account",
            category_name_vi="⬆️ Nâng cấp tài khoản",
            category_name_en="⬆️ Account Upgrades",
            product_types=("upgrade_account",),
        ),
        CategoryGroupingRule(
            id="shared_slot",
            category_name_vi="👥 Dùng chung / Slot",
            category_name_en="👥 Shared Slots",
            product_types=("slot",),
        ),
    ),
)


def _normalize_terms(raw_terms: Any, *, max_len: int) -> tuple[str, ...]:
    if not isinstance(raw_terms, (list, tuple)):
        return ()
    seen: set[str] = set()
    normalized: list[str] = []
    for item in raw_terms:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()[:max_len]
        if not cleaned:
            continue
        folded = cleaned.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        normalized.append(cleaned)
    return tuple(normalized)


def normalize_grouping_rule(
    rule: CategoryGroupingRule, *, fallback_id: str = "rule"
) -> CategoryGroupingRule | None:
    """Trim, bound, and validate a single grouping rule; return None if unmatchable."""
    name_vi = rule.category_name_vi.strip()[:120]
    name_en = rule.category_name_en.strip()[:120]
    if not name_vi and not name_en:
        return None
    if not name_vi:
        name_vi = name_en
    if not name_en:
        name_en = name_vi

    keywords = _normalize_terms(list(rule.keywords), max_len=120)
    product_types = _normalize_terms(list(rule.product_types), max_len=32)
    if not keywords and not product_types:
        return None

    rule_id = rule.id.strip()[:64] or fallback_id
    return CategoryGroupingRule(
        id=rule_id,
        category_name_vi=name_vi,
        category_name_en=name_en,
        keywords=keywords,
        product_types=product_types,
    )


def normalize_grouping_config(config: CategoryGroupingConfig) -> CategoryGroupingConfig:
    """Return a clean, bounded CategoryGroupingConfig."""
    fb_vi = config.fallback_category_vi.strip()[:120] or DEFAULT_FALLBACK_CATEGORY_VI
    fb_en = config.fallback_category_en.strip()[:120] or DEFAULT_FALLBACK_CATEGORY_EN
    rules: list[CategoryGroupingRule] = []
    seen_ids: set[str] = set()
    for idx, raw_rule in enumerate(config.rules):
        normalized = normalize_grouping_rule(raw_rule, fallback_id=f"rule-{idx + 1}")
        if normalized is None:
            continue
        rule_id = normalized.id
        if rule_id in seen_ids:
            rule_id = f"{rule_id[:56]}-{idx + 1}"
        seen_ids.add(rule_id)
        rules.append(
            CategoryGroupingRule(
                id=rule_id,
                category_name_vi=normalized.category_name_vi,
                category_name_en=normalized.category_name_en,
                keywords=normalized.keywords,
                product_types=normalized.product_types,
            )
        )
    return CategoryGroupingConfig(
        fallback_category_vi=fb_vi,
        fallback_category_en=fb_en,
        rules=tuple(rules),
    )


def parse_grouping_config(raw: dict[str, Any] | None) -> CategoryGroupingConfig | None:
    """Parse a JSON dict stored on SupplierSource.category_rules into a normalized config."""
    if not isinstance(raw, dict):
        return None

    fb_vi = str(raw.get("fallback_category_vi") or "").strip()[:120] or DEFAULT_FALLBACK_CATEGORY_VI
    fb_en = str(raw.get("fallback_category_en") or "").strip()[:120] or DEFAULT_FALLBACK_CATEGORY_EN
    raw_rules = raw.get("rules")
    parsed_rules: list[CategoryGroupingRule] = []
    if isinstance(raw_rules, list):
        for idx, item in enumerate(raw_rules):
            if not isinstance(item, dict):
                continue
            parsed_rules.append(
                CategoryGroupingRule(
                    id=str(item.get("id") or f"rule-{idx + 1}"),
                    category_name_vi=str(item.get("category_name_vi") or ""),
                    category_name_en=str(item.get("category_name_en") or ""),
                    keywords=_normalize_terms(item.get("keywords"), max_len=120),
                    product_types=_normalize_terms(item.get("product_types"), max_len=32),
                )
            )
    return normalize_grouping_config(
        CategoryGroupingConfig(
            fallback_category_vi=fb_vi,
            fallback_category_en=fb_en,
            rules=tuple(parsed_rules),
        )
    )


def dump_grouping_config(config: CategoryGroupingConfig) -> CategoryGroupingConfigDict:
    """Serialize a CategoryGroupingConfig to a JSON-ready dictionary."""
    normalized = normalize_grouping_config(config)
    return {
        "fallback_category_vi": normalized.fallback_category_vi,
        "fallback_category_en": normalized.fallback_category_en,
        "rules": [
            {
                "id": rule.id,
                "category_name_vi": rule.category_name_vi,
                "category_name_en": rule.category_name_en,
                "keywords": list(rule.keywords),
                "product_types": list(rule.product_types),
            }
            for rule in normalized.rules
        ],
    }


@lru_cache(maxsize=512)
def _token_boundary_pattern(keyword: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])")


def _keyword_matches(normalized_name: str, keyword: str) -> bool:
    folded = keyword.casefold()
    if not folded:
        return False
    if len(folded) <= 3 and folded.isascii() and folded.isalnum():
        return _token_boundary_pattern(folded).search(normalized_name) is not None
    return folded in normalized_name


def match_grouping_rule(
    name: str, product_type: str | None, rules: Sequence[CategoryGroupingRule]
) -> CategoryGroupingRule | None:
    """Match a product by keyword or product_type in rule priority order."""
    normalized_name = name.casefold()
    normalized_type = (product_type or "").strip().casefold()
    for rule in rules:
        if rule.keywords and any(_keyword_matches(normalized_name, kw) for kw in rule.keywords):
            return rule
        if (
            rule.product_types
            and normalized_type
            and any(pt.casefold() == normalized_type for pt in rule.product_types if pt)
        ):
            return rule
    return None
