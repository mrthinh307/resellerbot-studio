# Telegram Bot Platform (Flagship: SUPER MAX STORE)

This project is evolving from the single-bot **SUPER MAX STORE** into a **commercializable, multi-tenant Telegram Bot Platform (SaaS)**. Merchants sign into the Admin Portal to set up and operate their own Telegram bots from A to Z: creating or connecting a BotFather token, customizing shop branding and bot messages, configuring channels and notifications, connecting upstream supplier bot APIs, and managing categories, products, and orders.

**SUPER MAX STORE** ([Telegram bot](https://t.me/SuperMaxStoreBot), [Telegram channel](https://t.me/mmo_ai_free_today), public support `@josverstappen0203` and `@maxverstappen3007`) is the flagship **Tenant #1 / Bot #1** running on the platform.

## Product principles (Core + Plug-in Modules)

- **Bot Core (shared across all bots)**: BotFather token verification and lifecycle management, webhook/runtime orchestration, bilingual storefront support (`vi` / `en`), customizable shop branding and messages, channel/group enforcement and alerts, per-bot Telegram user tracking, and role-based access control (`super_admin` vs. `tenant_owner`).
- **Plug-in Modules (enabled per bot)**:
  - **Store (Catalog & Orders)**: Categories, products, VND/USD pricing, customer wallet, order history, and fulfillment templates.
  - **External Supplier Source Adapter**: Connects third-party supplier bot APIs—starting with `canboso_v2` (e.g., Tổng Kho Gmail: `GET /api/v2/telegram-buyer/products` and `POST /api/v2/telegram-buyer/purchase`)—so resellers can sync supplier catalogs, apply automated markup, and fulfill orders with margin.
  - Additional non-commerce modules (e.g., Lead/Broadcast, Paid Membership, Support Ticket, Affiliate) are intentionally deferred out of MVP while keeping Core modular.
- **MVP commercialization scope**: Super Admin provisions and manages tenant accounts manually first; self-serve merchant registration and subscription billing are deferred beyond MVP.

## Current implementation status

| Status | Scope |
| --- | --- |
| Implemented (multi-bot core & dynamic content) | `/start`, `/menu`, `/language`, `/support`, `/warranty`, `/api`, and channel-membership gates (`getChatMember`) render shop branding, banners (with `BannerFileIdCache`), taglines, support handles, channel links, and `/api` button visibility dynamically from per-bot `BotContext` (`bot_settings` + `enabled_modules`). |
| Implemented (multi-bot runtime) | `BotRuntimeManager` shares one `Dispatcher` across active bots (`bot_id` resolved per `Bot` / `bot_id`), serves `POST /webhooks/telegram/{bot_id}` with `X-Telegram-Bot-Api-Secret-Token` verification, syncs commands and webhooks via `POST /api/admin/bots/{bot_id}/runtime/sync`, and drives local development via `MultiPollingRunner` (`python -m telebot_studio`, with optional `--bot-id`, `--reconcile-interval`, and `--legacy-env`). |
| Implemented (catalog & supplier sync) | Shop, Products, and `/products` open the per-bot bilingual catalog. Customers browse visible categories and products, see VND list prices, stock availability badges (for tracked items), and descriptions, refresh listings, and return to the previous page. The category keyboard layout is configurable per bot (4×2 by default, up to 10 columns and 100 categories per page) and paginates larger catalogs. `/admin` lets the bot's configured `owner_telegram_id` create, rename, reorder, publish, and hide categories from a private chat with database audit entries. Pluggable `SupplierAdapter` (`canboso_v2`) tests connections, syncs upstream catalogs into per-source categories with automated markup/rounding pricing, preserves manual price/copy overrides, marks missing products out of stock, sends restock notifications, and runs periodic background auto-sync in `MultiPollingRunner`. |
| Implemented (Admin Web) | DB-backed multi-user auth (`super_admin`, `tenant_owner`), Super Admin tenant/user console, Tenant Owner bot CRUD with `getMe` verification, Bot Switcher, bilingual Categories/Products CRUD, persistent Bot Config (`Bot & Source`, `Shop & Content`, compressed ≤ 500 KB banner storage, encrypted `supplier_sources` with masked keys, live Test/Sync endpoints), per-bot Telegram category layout controls on the Categories page, and guided A–Z Setup Checklist (`/dashboard/setup`). |
| Sample / placeholder screens | Dashboard overview uses a labeled sample order dataset; Telegram Wallet, Purchase History, and API Access are placeholder screens; automated upstream purchase & fulfillment unlock in Milestone 5. |

## Platform transformation roadmap

| Milestone | Scope |
| --- | --- |
| **Milestone 1 — Multi-Tenant Foundation, Auth & Bot Management** *(Done)* | Switch primary storage to PostgreSQL (NeonDB via `asyncpg`); add `tenants`, `platform_users`, `bots`, and `bot_settings` tables; scope catalog, user preferences, and audit logs by `bot_id`; migrate existing **SUPER MAX STORE** data to Tenant #1 / Bot #1; add DB-backed multi-user auth, Super Admin tenant/user management, Tenant Owner bot CRUD with Telegram `getMe` verification, and Admin Web Bot Switcher. |
| **Milestone 2 — Bot Config Persistence & A–Z Setup Flow** *(Done)* | Persist `Bot & Source` (`bot_settings` + encrypted `supplier_sources` via migration `0006`) and `Shop & Content` configurations in PostgreSQL (removing all `localStorage` bot config storage), encrypt `BOT_TOKEN` & supplier API keys at rest with `Fernet` (returning masked values only), validate/compress ≤ 500 KB JPEG/PNG/WebP banners into `banner_data_url`, verify tokens live via Telegram `getMe` with compare-and-swap protection, and provide the DB-backed A–Z Setup Guide (`/dashboard/setup`) with atomic `POST /api/admin/bots/{bot_id}/activate`. |
| **Milestone 3 — Multi-Bot Telegram Runtime & Dynamic Content** *(Done)* | Remove hardcoded SUPER MAX STORE copy/links/handles from `bot/`; render branding, banners, taglines, support info, channel gates, and `/api` button visibility dynamically from `BotContext` per `bot_id`; add `BotRuntimeManager`, `POST /webhooks/telegram/{bot_id}`, `POST /api/admin/bots/{bot_id}/runtime/sync`, and `MultiPollingRunner` (`python -m telebot_studio`). |
| **Milestone 4 — External Supplier API Integration (`SupplierAdapter`)** *(Done)* | Build the pluggable `SupplierAdapter` framework starting with `canboso_v2` (`GET /api/v2/telegram-buyer/balance` and `GET /api/v2/telegram-buyer/products`), encrypted supplier API keys, test & catalog sync endpoints, automated markup/rounding calculation (including live re-pricing when `markup_percent` changes), stock/price updates, restock Telegram alerts, and background auto-sync in `MultiPollingRunner`. |
| **Milestone 4.5 — Bot Menu Builder & Custom Welcome** *(Implemented)* | Per-bot templates, VI/EN welcome, quick and inline keyboards, command controls, drafts, preview, publish and one-version recovery. New bots start blank. Existing bots retain the original layout until first publication. See the [operator guide](menu-builder.md). |
| **Milestone 5 — Per-Bot Wallet, Orders & Automated Fulfillment** | Implement per-bot customer wallet and checkout, automated upstream purchase via `POST /api/v2/telegram-buyer/purchase`, completion message delivery using configured bilingual templates, owner order alerts, and foundation for future internal parent-to-child reseller APIs. |

## Constraints and security

- Sell and deliver only digital goods and services the tenant has the right to distribute or transfer.
- Telegram requires Telegram Stars (`XTR`) for sales of digital goods within bots and Mini Apps where applicable. [Telegram Stars Payments](https://core.telegram.org/bots/payments-stars)
- Encrypt per-bot `BOT_TOKEN` and external supplier API keys at rest; never commit, log, or return raw secrets in API responses or client storage once persisted in backend.
