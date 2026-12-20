# Per-Bot Category Grid Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let each bot owner configure the row and column layout of the Telegram category picker.

**Architecture:** Persist dimensions in the existing per-bot `bot_settings` record, expose them through the existing bot-config API and Admin Portal form, and pass them through `BotContext` to the category keyboard renderer. The category page size is `rows × columns`; product layout stays unchanged.

**Tech Stack:** Python 3.13, SQLAlchemy, Alembic, FastAPI/Pydantic, aiogram, Next.js/React, TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-18-category-grid-settings-design.md`

## Global Constraints

- Default to 4 rows and 2 columns for existing and new bots.
- Require positive integer settings, at most 10 columns, and at most 100 category buttons per page.
- Keep catalog ordering, visibility filtering, and strict per-bot isolation unchanged.
- Keep Admin Portal copy localized in Vietnamese and English.
- Preserve applied migrations and add a new forward-only migration after `0010_supplier_category_grouping`.

## Review Focus

- Invalid values: zero, negative, non-integer, more than 10 columns, or `rows × columns > 100` must be rejected by the API and UI. Test in `test_bot_config_api.py` and validate before save in the Admin Portal.
- Defaults: existing rows after migration and newly created bots must resolve to 4×2. Test config responses and runtime defaults.
- Pagination boundary: exactly one full page has no next button; one extra category does. Test in `test_catalog.py`.
- Column layout: a 2×3 configuration renders at most six categories as three buttons per row. Test in `test_catalog.py`.
- Tenant isolation: saving dimensions for one bot must not change another bot. Test in `test_bot_config_api.py`.

---

### Task 1: Persist and validate per-bot dimensions

**Files:**
- Create: `apps/platform-backend/migrations/versions/0011_category_grid_settings.py`
- Modify: `apps/platform-backend/src/telebot_studio/db/models.py`
- Modify: `apps/platform-backend/src/telebot_studio/db/bot_config.py`
- Modify: `apps/platform-backend/src/telebot_studio/admin_api/app.py`
- Test: `apps/platform-backend/tests/test_bot_config_api.py`

**Interfaces:**
- Add `catalog_category_rows` (default 4) and `catalog_category_columns` (default 2) to `BotSetting`, `BotSettingsState`, `BotSettingsView`, and `BotConfigUpdateForm`.
- Validate rows in `[1, 100]`, columns in `[1, 10]`, and their product at `<= 100`.
- Include both fields in default state creation, database-state conversion, setting upsert, GET response, and PUT payload handling.

- [x] Add `test_category_grid_settings_default_and_put_round_trip`: GET returns 4×2, then PUT rows=5/columns=3 and GET returns 5×3.
- [x] Add `test_category_grid_settings_reject_invalid_dimensions`: reject rows 0 or 101, columns 0 or 11, and any pair whose product exceeds 100.
- [x] Add `test_category_grid_settings_remain_scoped_to_bot`: changing Bot A leaves Bot B at 4×2.
- [x] Run `python apps/platform-backend/tests/run.py -p test_bot_config_api.py` and confirm the new assertions fail before implementation.
- [x] Add non-null integer columns with server defaults 4 and 2 in migration `0011`; add matching SQLAlchemy fields and state conversions.
- [x] Add the Pydantic cross-field product validation and serialize both fields in bot-config responses.
- [x] Run `python apps/platform-backend/tests/run.py -p test_bot_config_api.py` and confirm the new assertions pass.

### Task 2: Render category pages using configured dimensions

**Files:**
- Modify: `apps/platform-backend/src/telebot_studio/bot/context.py`
- Modify: `apps/platform-backend/src/telebot_studio/bot/routers/catalog.py`
- Modify: `apps/platform-backend/src/telebot_studio/bot/routers/menu.py`
- Modify: `apps/platform-backend/src/telebot_studio/bot/keyboards.py`
- Test: `apps/platform-backend/tests/test_catalog.py`
- Test: `apps/platform-backend/tests/test_bot_dynamic_content.py`

**Interfaces:**
- Add `catalog_category_rows: int = 4` and `catalog_category_columns: int = 2` to `BotContext`; populate them from the selected bot's settings in `DatabaseBotContextLoader`.
- Pass `BotContext` from `menu.py` into `catalog_entry`; callback handling already receives it.
- Add a `columns` argument to `catalog_categories_keyboard`; use it to group category buttons into rows.
- Compute category `page_size` as `rows × columns`; fetch `page_size + 1`, render only `page_size`, and retain existing navigation behavior. Replace the shared `PAGE_SIZE` with a dynamic category size and `PRODUCT_PAGE_SIZE = 8` so products remain unchanged.
- Verify `DatabaseBotContextLoader` maps the saved dimensions to the correct bot context and defaults bots without a settings row to 4×2.

- [x] Add `test_categories_keyboard_uses_configured_columns_and_page_size`: with 2×3 settings and seven categories, render six as three buttons per row and show next; next page renders one and no next.
- [x] Add `test_default_category_grid_stays_four_by_two`: default context renders eight categories in two columns and exposes next when a ninth exists.
- [x] Add `test_database_context_loads_catalog_grid_settings`: a configured bot loads its stored dimensions and a bot without a settings row defaults to 4×2.
- [x] Run `python apps/platform-backend/tests/run.py -p test_catalog.py` and confirm the new assertions fail before implementation.
- [x] Load settings into `BotContext` and thread the context through the catalog entry path.
- [x] Replace the fixed category page size and two-column grouping with configured values while leaving product pagination at 8.
- [x] Run `python apps/platform-backend/tests/run.py -p test_catalog.py` and confirm the new assertions pass.

### Task 3: Expose the controls from the Categories page

**Files:**
- Modify: `apps/admin-web/app/dashboard/bot-config/bot-config-store.tsx`
- Modify: `apps/admin-web/app/dashboard/bot-config/shop-content/shop-content-form.tsx`
- Modify: `apps/admin-web/app/dashboard/categories/category-manager.tsx`
- Create: `apps/admin-web/app/dashboard/categories/category-grid-settings-sheet.tsx`
- Modify: `apps/admin-web/lib/i18n/messages.vi.ts`
- Modify: `apps/admin-web/lib/i18n/messages.en.ts`

**Interfaces:**
- Keep numeric `catalog_category_rows` and `catalog_category_columns` fields in the bot-config response/update contract.
- Store draft values as strings for number inputs; hydrate them from the API and serialize validated integers in the save payload.
- Add a **Telegram layout** toolbar button to the Categories page. Open a side sheet that fetches the selected bot's config when opened and saves updated grid fields through the existing config API, preserving the latest values for other settings.
- Remove the inline layout card from Shop & Content. Add localized sheet labels, help text, and validation text. Enforce rows 1–100, columns 1–10, and product `<= 100` before save.
- Before a full config PUT from another open form, fetch the latest category grid values so an older Shop & Content tab cannot restore a stale layout.

- [x] Read the relevant guide under `apps/admin-web/node_modules/next/dist/docs/` before editing the Admin Portal.
- [x] Add the two fields to API types, default draft state, response hydration, and save serialization.
- [x] Remove the inline layout card from Shop & Content and add the Telegram layout side sheet to the Categories page.
- [x] Add localized sheet inputs and block invalid submissions; preserve other bot settings by reading the latest config before save.
- [x] Preserve latest category grid values when another full config form saves.
- [x] Run `npm run lint` and `npm run build` from `apps/admin-web/`, then inspect the rendered Categories page and sheet.

### Task 4: Update platform documentation and run required backend verification

**Files:**
- Modify: `docs/project-context.md`
- Modify: `docs/architecture.md`
- Modify: `apps/platform-backend/tests/test_admin_api.py`
- Modify: `apps/platform-backend/tests/test_migration_0005.py`
- Modify: `apps/platform-backend/tests/test_supplier_sync.py`

- [x] Document per-bot category grid settings, defaults, limits, and pagination behavior; update migration-head assertions to `0011_category_grid_settings`.
- [x] Run `python apps/platform-backend/tests/run.py` from the repository root for the full SQLite suite.
- [x] Run `python -m ruff check .` and `python -m ruff format --check .` from the repository root.
