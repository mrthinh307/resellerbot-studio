# Platform Architecture

The monorepo contains two applications: `apps/platform-backend/` owns Python domain logic, persistence, Alembic migrations, the Telegram adapter, and the FastAPI admin API; `apps/admin-web/` owns the Next.js App Router admin interface.

This document covers the **implemented platform baseline (Milestones 1–5)** and the **target multi-tenant platform architecture** (see [Project Context](project-context.md) and [Store Operations](store-operations.md)).

## Current implementation (Milestones 1–5)

`apps/platform-backend/` uses Python 3.13, `aiogram` with multi-bot webhooks and `MultiPollingRunner`, FastAPI, SQLAlchemy (async), PostgreSQL (NeonDB via `asyncpg`) as the primary database, and Alembic migrations.

```text
Telegram update (Webhook / MultiPollingRunner)
  → BotRuntimeManager → Dispatcher → BotContextMiddleware & ChannelGateMiddleware
  → Routers (per-bot BotContext, UserRepository, CatalogRepository) → PostgreSQL / SQLite
```

### Source map

| Path | Responsibility |
| --- | --- |
| [Admin Web](../apps/admin-web/) | Bilingual (EN/VI) Next.js Admin Portal with real Store Overview & health alerts, Owner/Super Admin login, Tenants & Bots management, Bot Switcher, Categories/Products CRUD (`fulfillment_mode`), Orders (`/dashboard/orders`), Customers & Wallets + Unmatched Bank Events (`/dashboard/customers`), Inventory (`/dashboard/inventory`), DB-backed Bot Config (`Bot & Source`, `Shop & Content`, `Bot menu`, `Banking`, compressed banner upload, encrypted `supplier_sources`), and guided A–Z Setup (`/dashboard/setup`). |
| [Admin API](../apps/platform-backend/src/resellerbot_studio/admin_api/) | Authenticates `platform_users` (Argon2id + `admin_web_sessions`), enforces tenant/`bot_id` isolation, masks `Fernet`-encrypted secrets, calls `PlatformRepository`, `BotConfigRepository`, `CatalogRepository`, `SupplierSyncService`, and `store/` services, serves `POST /webhooks/telegram/{bot_id}` and `POST /webhooks/bank/sepay/{bot_id}` (HMAC-SHA256), and exposes `/overview`, `/orders`, `/customers`, `/inventory`, `/bank-settings`, `/bank-events`, runtime sync, and supplier `/test` & `/sync` endpoints. |
| [Store Domain](../apps/platform-backend/src/resellerbot_studio/store/) | Implements 64-bit integer VND ledger & wallets, `NP...` top-ups, SePay HMAC webhook processing & review resolution, checkout across `supplier`/`inventory`/`manual` modes, supplier purchase coordination, refunds & reconciliation, chunked Telegram delivery & owner alerts, and the durable `StoreJobWorker` (`supplier_purchase`, `supplier_reconcile`, `inventory_deliver`, `telegram_deliver`, `telegram_notify_customer`, `telegram_notify_owner`). |
| [Supplier Integrations](../apps/platform-backend/src/resellerbot_studio/suppliers/) | Defines the pluggable `SupplierAdapter` protocol, `CanbosoV2Adapter` (`canboso_v2` Buyer API v2.3.0), reseller markup/rounding pricing, and `SupplierSyncService` for connection testing, catalog upsert/out-of-stock sync, and restock Telegram notifications. |
| [Python entry point](../apps/platform-backend/src/resellerbot_studio/__main__.py) | Loads DB and encryption config, applies migrations, and starts `MultiPollingRunner` for active DB bots (supporting `--bot-id`, `--reconcile-interval`, and `--legacy-env`). |
| [Telegram adapter](../apps/platform-backend/src/resellerbot_studio/bot/) | Loads per-bot `BotContext`, enforces `ChannelGateMiddleware`, manages `BotRuntimeManager` and `MultiPollingRunner`, registers dynamic per-bot commands, and delivers bilingual messages and keyboards. |
| [Language preferences](../apps/platform-backend/src/resellerbot_studio/user_language.py) | Defines supported languages (`vi`, `en`) and the language preference interface used by routers. |
| [Persistence](../apps/platform-backend/src/resellerbot_studio/db/) | Manages the engine lifecycle, SQLAlchemy models, Alembic runner, user preferences, sessions, and catalog reads/writes. |
| [Alembic migrations](../apps/platform-backend/migrations/) | Stores schema history (`0001`–`0016`) for user preferences, catalog, audit log, admin web sessions, multi-tenant tables, supplier sync, versioned bot menus, category grid settings, store ledger (`0012_store_ledger`), orders/inventory/jobs (`0013_store_orders`), SePay bank settings/topups/events (`0014_store_banking`), category colors (`0015_category_colors`), and Telegram out-of-stock visibility (`0016_out_of_stock_visibility`). |
| [Menu Builder](../apps/platform-backend/src/resellerbot_studio/menu/) | Defines the bilingual menu schema, templates, Core and Store actions, field checks, and welcome rendering. |
| [Backend tests](../apps/platform-backend/tests/) | Exercises simulated Telegram updates, persistence, migrations, Admin API endpoints, tenant/bot isolation, secret encryption, and concurrent writes on PostgreSQL/SQLite. |

### Current configuration, bot behavior, and Admin Web

- **Configuration**: `config.py` reads `.env` and environment variables (`DATABASE_URL`, `APP_ENCRYPTION_KEY`, `TELEGRAM_WEBHOOK_BASE_URL`, `BOT_RECONCILE_INTERVAL_SECONDS`, `SUPPLIER_SYNC_INTERVAL_SECONDS`, `USD_TO_VND_RATE`, `BOT_TOKEN`, `OWNER_TELEGRAM_ID`, `ADMIN_EMAIL`, `ADMIN_PASSWORD_HASH`, `ADMIN_WEB_ORIGIN`; the backend test runner defaults to temporary SQLite and reads `TEST_DATABASE_URL` from the process environment for `--postgres`). PostgreSQL/NeonDB URLs (`postgres://`, `postgresql://`, `sslmode`, `channel_binding`, `-pooler`) are normalized for `asyncpg`.
- **Telegram multi-bot runtime**: `BotRuntimeManager` shares one `Dispatcher` across active bots (`BotContextMiddleware` resolves `bot_id`, loads `BotContext` from `DatabaseBotContextLoader`, and binds per-bot `UserRepository` / `CatalogRepository`; `ChannelGateMiddleware` checks channel membership via `getChatMember`). `/start` and language selection attach the dynamic quick keyboard (toggling `/api` via `show_api_key_button` and store entries via `enabled_modules`); `/menu` opens the inline menu; `catalog.py` renders visible categories and products per `bot_id` in `sort_order` with stock badges for supplier-tracked items. The category grid uses the bot's configured `catalog_category_rows` × `catalog_category_columns` (default 4×2, at most 10 columns and 100 category buttons per page), with previous/next pagination. Per-bot `owner_telegram_id` enables `/admin` in private chat with `CatalogAdminAudit` entries. `python -m resellerbot_studio` runs `MultiPollingRunner` to reconcile active DB bots every `BOT_RECONCILE_INTERVAL_SECONDS` (default `15.0`, minimum `3.0`) and auto-sync connected suppliers every `SUPPLIER_SYNC_INTERVAL_SECONDS` (default `300.0`, `0` disables, otherwise `>= 30.0`, with per-source `429` cooldown), while `--legacy-env` preserves `.env` `BOT_TOKEN` polling for `bot_id=1`.
- **Admin Web & API**: Next.js proxies `/api/admin/` to FastAPI. `ADMIN_EMAIL` and Argon2id `ADMIN_PASSWORD_HASH` bootstrap the initial `super_admin` record; day-to-day login validates database-backed `platform_users` credentials (with bounded per-IP/email rate limiting) and issues per-user HTTP-only sessions in `admin_web_sessions` (`telebot_admin`, 8h TTL). Roles and tenant ownership guard screens and endpoints, writes enforce origin checks (bypassed only for `/webhooks/telegram/{bot_id}` which verifies `X-Telegram-Bot-Api-Secret-Token` via `hmac.compare_digest`), and audit rows attribute changes to `actor_user_id` and `bot_id`. Bots persist `bot_settings` (`GET`/`PUT`/`reset`), encrypted `supplier_sources`, Canvas-compressed and server-validated (JPEG/PNG/WebP magic bytes, ≤ 500 KB) `banner_data_url`, live Telegram `getMe` verification with CAS `bot_token_changed` protection, atomic `/activate` (generating `webhook_secret` if missing and performing best-effort runtime sync when `TELEGRAM_WEBHOOK_BASE_URL` is configured), and explicit `POST /api/admin/bots/{bot_id}/runtime/sync` from `/dashboard/setup` with zero secrets stored in browser `localStorage`. Categories and Products support server-side pagination, status/search filtering, URL query sync, drag-and-drop and inline `sort_order` editing, bulk visibility/delete actions, and an offline `emojibase-data` Telegram-style Unicode emoji picker.

---

## Target multi-tenant platform architecture (Milestones 1–5)

```text
Super Admin  ──► Platform Console (Tenants & Merchant Accounts)
Tenant Owner ──► Admin Portal (Bot Switcher + A-Z Setup + Catalog + Orders)
                      │
                      ▼
             FastAPI Backend (RBAC + bot_id Scoping + Secret Encryption)
            ┌─────────┼──────────────────────────────────┐
            ▼         ▼                                  ▼
      Database    Multi-Bot Runtime               Supplier Adapters
   (bot_id scoped) (Webhook / Multi-polling)      ├─ canboso_v2 (Tổng Kho Gmail)
    • tenants      • 1 backend serves N bots      ├─ generic_rest (future)
    • platform_users • dynamic BotContext per ID  └─ internal_bot (future)
    • bots & bot_settings
    • catalog, users, wallets, orders (isolated per bot_id)
```

### 1. Data isolation model

- **Tenants & users**: `tenants` represent customer workspaces (`id`, `slug`, `name`, `status`, `max_bots`). `platform_users` stores DB-backed credentials with roles `super_admin` and `tenant_owner` (`tenant_id` nullable for `super_admin`).
- **Bots & settings**: `bots` (`id`, `tenant_id`, `name`, `slug`, `bot_token_encrypted`, `telegram_bot_id`, `telegram_username`, `owner_telegram_id`, `status`, `webhook_secret`, `enabled_modules`) and 1-to-1 `bot_settings` hold branding, banner, support contacts, channel/topic enforcement, markup rules, currency mode, notification switches, and bilingual completion templates.
- **Per-bot scoping**: `catalog_categories`, `catalog_products`, `catalog_admin_audit`, and future store tables (`supplier_sources`, `bot_wallets`, `orders`) carry `bot_id` foreign keys and indexed filters. `user_preferences` uses a composite primary key `(bot_id, telegram_user_id)` so the same Telegram user interacting with multiple platform bots maintains isolated language and account state.
- **Flagship migration**: Existing single-bot data for **SUPER MAX STORE** is migrated cleanly into **Tenant #1 / Bot #1** (`bot_id = 1`).

### 2. Core + Plug-in Modules separation

- **Core** owns authentication, tenant management, bot lifecycle, `bot_settings`, multi-bot runtime dispatch, and per-bot `user_preferences`.
- **Modules** are gated via `bots.enabled_modules` (e.g., `["store"]`). The Store module owns catalog management, `supplier_sources`, sync jobs, wallets, and order fulfillment. New non-commerce modules can plug into `BotContext` without altering Core tables.

### 3. Secret encryption at rest

- Sensitive credentials (`bots.bot_token_encrypted`, `supplier_sources.api_key_encrypted`) are encrypted symmetrically using `Fernet` (`cryptography`) keyed by `APP_ENCRYPTION_KEY`.
- API responses never return raw tokens or supplier keys—only masked indicators (e.g., `123456:AA...xyz`), verification status, and metadata.

### 4. Multi-bot Telegram runtime (Milestone 3 — Done)

- **Production**: A single FastAPI application receives Telegram updates at `POST /webhooks/telegram/{bot_id}`, verifying `X-Telegram-Bot-Api-Secret-Token` against the bot's stored `webhook_secret`, and dispatches updates using a shared `Dispatcher` hydrated with a request-scoped `BotContext`. `POST /api/admin/bots/{bot_id}/runtime/sync` registers per-bot chat commands and configures or deletes Telegram webhooks when `TELEGRAM_WEBHOOK_BASE_URL` is set.
- **Local development**: `python -m resellerbot_studio` runs `MultiPollingRunner` for all active bots in PostgreSQL/SQLite (with optional `--bot-id`, `--reconcile-interval`, and `--legacy-env`) so local testing requires no public tunnel.
- **Dynamic rendering**: All Telegram copy, banners, support handles, channel join checks (`getChatMember`), and `/api` button visibility read from `BotContext` (`bot_settings`) instead of hardcoded brand constants.

### Per-bot menu publication

- Migration `0008_bot_menu_builder` freezes the original layout at version 0. The bot creation transaction inserts a blank version 1. Each `bot_menus` row belongs to a single bot, with a draft, a published snapshot and one previous snapshot. Supplier imports and general settings resets leave those snapshots intact.
- Under `/api/admin/bots/{bot_id}/menu`, GET reads the editor state, `/templates` and `/actions` list per-bot choices, and POST `/preview` renders both languages with sample data. PUT or DELETE `/draft`, POST `/restore` and POST `/publish` require the current revision. The API verifies the active bot and tenant, locks the bot, rejects stale edits with 409 and checks category ownership and visibility before publication.
- Runtime loads the published JSON per update, filters actions by module, settings and visible categories, then maps private-chat text by locale. `user_preferences.last_menu_version` identifies outdated reply keyboards. Inline actions use `mb:<version>:<id>`. Version 0 accepts the original callbacks. The owner-only admin router and channel gate still run before customer menu routing.
- Publication commits before registering commands for private chats (default, VI and EN). A successful sync records the matching version. Pending versions retry during polling reconciliation or every 30 seconds under webhooks. Operators can also trigger `/runtime/sync`. The legacy environment runner checks its configured bot separately.

### 5. Supplier Adapter pattern (Milestone 4 — Done; Milestone 5 — Purchase)

- A common `SupplierAdapter` interface abstracts `fetch_balance()`, `list_products()`, and `test_connection()` behind provider-specific implementations (with `purchase()` planned for Milestone 5).
- The first concrete adapter targets `canboso_v2` (`GET /api/v2/telegram-buyer/balance` and `GET /api/v2/telegram-buyer/products`; `POST /api/v2/telegram-buyer/purchase` in Milestone 5).
- Linked `catalog_products` store `source_id`, `external_product_id`, `external_product_type`, `purchase_requirements`, `source_price_vnd`, `stock_quantity`, `pricing_mode` (`markup` vs. `manual`), and `last_synced_at`, allowing merchants to mix self-stocked and supplier-synced items in one storefront while preserving manual edits and re-pricing `markup` items when `markup_percent` changes.

### 6. Admin Web multi-tenant flow

- `GET /api/admin/session` returns `{ user, active_bot_id, bots }`.
- A Sidebar **Bot Switcher** updates the active bot (`PUT /api/admin/session/active-bot` and `X-Bot-Id` request header), scoping Categories, Products, and Bot Config pages to the selected bot.
- Platform administration screens (`/dashboard/tenants`) are visible and authorized exclusively for `super_admin`.
