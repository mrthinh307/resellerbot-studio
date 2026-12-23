<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## Admin Portal Platform Guidelines

This Admin Portal serves **ResellerBot Studio**, a multi-tenant Telegram bot platform (with **SUPER MAX STORE** as Tenant #1 / Bot #1).

- **Role & Tenant Awareness**: Respect `super_admin` vs. `tenant_owner` roles. Gate platform-wide screens (such as Tenants/Customers management) to `super_admin`, and scope bot-specific screens (Categories, Products, Bot Config, Orders) to the active bot selected via the Sidebar Bot Switcher (`X-Bot-Id` / active session bot).
- **UI & Component Conventions**: Keep resource screens inside `app/dashboard/layout.tsx` and extend `lib/admin-navigation.ts`. Use existing shadcn/ui tokens and components: tables for lists, sheets for create/edit forms, alert dialogs for destructive or customer-visibility actions, plus loading, empty, and retry states, inline field errors, and toast confirmations.
- **Bilingual i18n**: Keep all Admin Portal UI copy localized in both English (`en`) and Vietnamese (`vi`) under `lib/i18n/`; do not add untranslated hardcoded text.
- **Secret Handling**: Treat `BOT_TOKEN` and supplier API keys as write-only secrets once connected to backend APIs—never persist real secrets in `localStorage` or display unmasked server secrets.
