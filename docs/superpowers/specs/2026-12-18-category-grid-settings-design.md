# Per-Bot Category Grid Settings

## Intent

Let each tenant owner choose how many rows and columns the category picker shows for their bot. This replaces the current fixed eight-category page while keeping pages manageable.

## Goals

- Add numeric row and column settings to that bot's **Categories** page in the Admin Portal, opened from a **Telegram layout** toolbar button in a side sheet.
- Keep the existing layout as the default: 4 rows × 2 columns.
- Show up to `rows × columns` categories per page and preserve previous/next navigation.
- Persist settings per bot and apply them in the Telegram catalog at runtime.
- Accept entered values rather than offering only preset layouts. Validate positive integers and cap a page at 100 category buttons; cap columns at 10 to avoid unusable narrow buttons.

## Non-Goals

- Changing the product list layout or its page size.
- Changing the bot menu builder or adding Telegram `/admin` controls for this setting.
- Removing category pagination.

## Approaches

1. **Global or environment setting:** small code change, but all bots share one layout. This does not meet per-bot customization.
2. **Per-bot settings in Admin Portal (chosen):** store rows/columns with the existing bot settings, expose them in a side sheet from the **Categories** page, and use them when rendering category pages. This places the setting alongside the catalog it controls and preserves tenant isolation.
3. **Configure products too:** add a separate grid for product buttons. This expands the request and changes a screen the user did not ask to customize.

The user chose category-only settings per bot in the Admin Portal.

## Constraints and Behavior

- Add a forward-only migration to `bot_settings`; existing and new bots default to 4 rows and 2 columns.
- Backend validation requires positive integers, at most 10 columns, and at most 100 category buttons per page.
- The catalog query uses the configured page size plus one item to detect a next page. Category ordering, visibility filtering, and per-bot isolation remain unchanged.
- The Admin API must return and save these values under the selected `bot_id`.

## Expected Files

- Backend persistence and migration: `db/models.py`, `db/bot_config.py`, a new migration after `0010_supplier_category_grouping`.
- Runtime rendering: `bot/context.py`, `bot/routers/catalog.py`, and the caller in `bot/routers/menu.py`.
- Admin API: `admin_api/app.py`.
- Admin UI and translations: `app/dashboard/categories/category-manager.tsx`, `category-grid-settings-sheet.tsx`, `app/dashboard/bot-config/shop-content/shop-content-form.tsx`, `app/dashboard/bot-config/bot-config-store.tsx`, and both locale message files.
- Coverage: existing bot-config API and catalog tests.

## Verification Plan

- Check default 4×2 rendering, custom row/column rendering, pagination boundaries, and persistence/isolation by bot.
- Run the repository's required backend SQLite suite and Admin Web lint/build after implementation.
