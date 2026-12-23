import re
from unicodedata import normalize

from resellerbot_studio.menu.schemas import MenuConfig, MenuIssue

_VARIABLE = re.compile(r"\{(first_name|username|shop_name|tagline)\}")


def render_welcome(
    config: MenuConfig,
    language: str,
    *,
    shop_name: str,
    tagline: str,
    first_name: str | None,
    username: str | None,
) -> str:
    welcome = config.welcome
    if welcome.mode == "custom":
        values = {
            "shop_name": shop_name,
            "tagline": tagline.strip(),
            "first_name": first_name or "",
            "username": username or "",
        }
        # Substitute once. Values supplied by the user are never parsed as expressions.
        text = _VARIABLE.sub(lambda match: values[match[1]], getattr(welcome, language)).strip()
        if text:
            return text[:4096]
    greeting = (
        f"⚡ Chào mừng đến với {shop_name}!" if language == "vi" else f"⚡ Welcome to {shop_name}!"
    )
    return f"{greeting}\n\n{tagline.strip()}" if tagline.strip() else greeting


def menu_issues(
    config: MenuConfig,
    *,
    shop_name: str,
    tagline: str,
    categories: dict[int, bool],
) -> list[MenuIssue]:
    issues: list[MenuIssue] = []

    def report(path: str, code: str) -> None:
        issues.append(MenuIssue(path=path, code=code))

    if config.welcome.mode == "custom":
        maximums = {
            "shop_name": len(shop_name),
            "tagline": len(tagline),
            "first_name": 128,
            "username": 64,
        }
        for lang in ("vi", "en"):
            text = getattr(config.welcome, lang)
            path = f"welcome.{lang}"
            literal = _VARIABLE.sub("", text)
            if not text.strip():
                report(path, "required")
            elif "{" in literal or "}" in literal:
                report(path, "invalid_variable")
            elif len(literal) + sum(maximums[key] for key in _VARIABLE.findall(text)) > 4096:
                report(path, "too_long")

    ids = set()
    labels = set()
    for name in ("quick_menu", "inline_menu"):
        keyboard = getattr(config, name)
        if keyboard.enabled and not any(b.visible for row in keyboard.rows for b in row):
            report(name, "empty_menu")
        for row_num, row in enumerate(keyboard.rows):
            for col, button in enumerate(row):
                path = f"{name}.rows.{row_num}.{col}"
                if button.id in ids:
                    report(path + ".id", "duplicate_id")
                ids.add(button.id)
                for lang in ("vi", "en"):
                    label = normalize("NFC", getattr(button.label, lang).strip())
                    field = f"{path}.label.{lang}"
                    if not label:
                        report(field, "required")
                    elif len(label) > 64:
                        report(field, "too_long")
                    elif label.startswith("/") or any(ord(c) < 32 for c in label):
                        report(field, "invalid_label")
                    if name == "quick_menu" and label:
                        key = (lang, label)
                        if key in labels:
                            report(field, "duplicate_label")
                        labels.add(key)
                    if button.action.type == "core.message" and (
                        not button.action.content
                        or not getattr(button.action.content, lang).strip()
                    ):
                        report(f"{path}.action.content.{lang}", "required")
                action = button.action
                if action.type == "core.url" and not action.url:
                    report(path + ".action.url", "required")
                if action.type == "store.category" and not categories.get(action.category_id):
                    report(path + ".action.category_id", "unavailable_category")
    for index, command in enumerate(config.commands):
        for lang in ("vi", "en"):
            text = getattr(command.description, lang)
            field = f"commands.{index}.description.{lang}"
            if command.enabled and not text:
                report(field, "required")
            elif len(text) > 256:
                report(field, "too_long")
    return issues
