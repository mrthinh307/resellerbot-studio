from unittest import TestCase

from pydantic import ValidationError

from resellerbot_studio.menu.schemas import MenuConfig
from resellerbot_studio.menu.service import menu_issues, render_welcome
from resellerbot_studio.menu.templates import menu_template


class MenuServiceTests(TestCase):
    def test_templates_are_independent_and_blank_has_no_commands(self):
        blank = menu_template("blank")
        self.assertFalse(blank.quick_menu.enabled)
        self.assertFalse(blank.inline_menu.rows)
        self.assertFalse(any(command.enabled for command in blank.commands))
        full = menu_template("full_store")
        full.quick_menu.rows.clear()
        self.assertEqual(len(menu_template("full_store").quick_menu.rows), 3)

    def test_welcome_replaces_only_known_placeholders_once(self):
        menu = menu_template("blank")
        menu.welcome.mode = "custom"
        menu.welcome.vi = "{first_name} {shop_name} {username} {tagline}"
        self.assertEqual(
            render_welcome(
                menu, "vi", shop_name="ABC", tagline="✨", first_name="{username}", username=None
            ),
            "{username} ABC  ✨",
        )
        menu.welcome.vi = "{shop_name.__class__}"
        self.assertIn(
            "invalid_variable",
            [issue.code for issue in menu_issues(menu, shop_name="ABC", tagline="", categories={})],
        )

    def test_duplicate_text_and_unsafe_actions(self):
        config = menu_template("basic_store")
        first, second = config.quick_menu.rows[0]
        second.label.vi = "  " + first.label.vi
        issues = menu_issues(config, shop_name="ABC", tagline="", categories={})
        self.assertIn("duplicate_label", [i.code for i in issues])
        data = config.model_dump(exclude_none=True)
        for action in [
            {"type": "admin"},
            {"type": "core.url", "url": "javascript:alert(1)"},
            {"type": "core.profile", "category_id": 7},
        ]:
            with self.subTest(action=action), self.assertRaises(ValidationError):
                data["quick_menu"]["rows"][0][0]["action"] = action
                MenuConfig.model_validate(data)
