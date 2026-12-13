# Telegram Admin Implementation Plan

Milestone 1 shipped in Telegram. Admin Web is now the planned product management interface. The paths below describe the repository at the time this plan was written.

**Goal:** Let the owner manage categories and products from a private Telegram chat and verify changes through the customer catalog.

**Architecture:** The Telegram router handles prompts, buttons, and draft state. Application functions validate catalog changes, and the repository persists each change with its audit entry in one transaction.

**Tech stack:** Python 3.13, aiogram, SQLAlchemy, SQLite for development, Alembic, and unittest.

**Requirements:** [Project context](../../project-context.md) and [current architecture](../../architecture.md).

## Global constraints

- Use the configured numeric Telegram user ID to authorize every admin command, callback, and form submission in private chat.
- Start with one owner through `OWNER_TELEGRAM_ID`. An unset value disables admin access. An invalid value produces a clear startup configuration error without echoing the value.
- Keep UI copy in Vietnamese and English. Use the saved language, with English as the admin fallback when no preference is set.
- Keep `/admin` out of the public command list. Preserve current customer navigation and catalog filters.
- Use the existing catalog tables and add a separate Alembic revision for the audit table. Inventory, orders, payments, and additional staff roles are future milestones.

## Milestone 1 — Owner access and category management

Owner flow: `/admin` → **Categories** → **Add category** or select an existing category. The list shows both hidden and visible categories, with pagination. The detail screen offers **Edit name**, **Change order**, and **Publish** or **Hide**.

### Task 1 — Restrict admin access

**Files:** `supermax_store/config.py`, `.env.example`, `supermax_store/__main__.py`, `supermax_store/bot/dispatcher.py`, new `supermax_store/bot/routers/admin.py`, `supermax_store/bot/keyboards.py`, `supermax_store/bot/localization.py`, and new `tests/test_admin.py`.

- [ ] Load the owner ID at startup and pass it to the dispatcher. Use a single authorization check for the admin router's message and callback paths.
- [ ] Open the bilingual admin menu for the configured owner in private chat. Confirm that a regular user, a group request, an unset owner ID, and a forged admin callback cannot enter the flow or perform writes.
- [ ] Verify that ordinary customer commands still work with admin access disabled.

### Task 2 — Manage categories and record changes

**Files:** The admin router, keyboards, and localization from Task 1, new `supermax_store/catalog_admin.py`, `supermax_store/db/catalog.py`, `supermax_store/db/models.py`, a new revision under `migrations/versions/`, and `tests/test_admin.py`.

- [ ] Support listing and opening hidden and visible categories in the admin menu. Use display order and ID for stable pagination.
- [ ] Collect and validate Vietnamese and English names after trimming whitespace. Require 1–120 characters per name. Accept a non-negative, 32-bit sort order and use `0` for new categories by default.
- [ ] Preview writes before confirmation. Create categories hidden by default. Let the owner cancel a draft. Bind confirmation to the active draft and serialize updates within the owner's chat so repeated or stale callbacks cannot repeat a write. Accept form text only when it replies to the current prompt.
- [ ] Save the catalog change and an audit entry in one transaction. The audit stores the actor ID, action, entity type and ID, and timestamp. Verify that an audit write failure rolls back the category change and that a failed save reports failure to the owner.
- [ ] When hiding a category, preserve its product records and individual visibility settings. Warn the owner in the confirmation screen that products in that category will disappear from the customer catalog. Verify that products previously visible return when the category is published again.
- [ ] Test creation, cancellation, editing, sorting, hiding, publishing, invalid input, and a repeated confirmation. Run migrations on temporary SQLite and exercise the customer catalog before and after a category is published.

**Acceptance:** The owner can create a category, see its hidden status, publish it, check it in the customer catalog by refreshing, and hide it again. Customer accounts cannot mutate it. Each successful write has one audit entry.

## Milestone 2 — Product management

**Files:** The same admin, validation, and repository modules, `tests/test_admin.py`, and `tests/test_catalog.py`. The existing product columns cover this milestone.

- [ ] Add **Products** to `/admin` after the category flow is accepted. Let the owner select a category, list its products, and create or edit a product.
- [ ] Support the category, Vietnamese and English names and descriptions, positive integer VND list price, sort order, and publish or hide actions. Save new products hidden and reuse preview, confirmation, authorization, and audit behavior.
- [ ] Verify a published product appears in its visible category, edits are visible after a refresh, and hiding the product or its category removes it from customer browsing.

**Acceptance:** The owner can maintain the catalog from Telegram. A customer can browse the approved changes through the existing Shop flow.

## Verification and rollout

- [ ] Run `python -m unittest discover -s tests`, `python -m ruff check .`, `python -m ruff format --check .`, and `git diff --check`.
- [ ] Update `docs/architecture.md` and `docs/project-context.md` for the shipped behavior. Document the owner setting and activation in the setup instructions.
- [ ] Have the owner verify Milestone 1 on Telegram before starting Milestone 2. Use temporary databases and simulated Telegram updates for automated testing. The owner controls the running bot and its restart.
