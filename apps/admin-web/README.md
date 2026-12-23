# ResellerBot Studio Admin Portal

Admin Web uses Next.js App Router, TypeScript, and the official shadcn/ui [Dashboard 01](https://ui.shadcn.com/blocks/dashboard), [Sidebar 07](https://ui.shadcn.com/blocks/sidebar#sidebar-07), and [Login 03](https://ui.shadcn.com/blocks/login#login-03) blocks. It is evolving into the multi-tenant management portal where merchants set up and run Telegram bots from A to Z (bot connection, supplier API sources, shop branding/content, and catalog management), with **SUPER MAX STORE** as Tenant #1 / Bot #1.

The bilingual (EN/VI) Categories and Products pages read and write the backend catalog, including `fulfillment_mode` badges (`unconfigured`, `inventory`, `manual`, `supplier`), search, URL query sync, drag-and-drop and inline ordering, bulk actions, and an offline Telegram-style emoji picker. Bot Config saves shop settings, supplier connections, and SePay **Banking** settings (write-only encrypted webhook secret) through the Admin API. Under [Bot menu](../../docs/menu-builder.md), edit and preview a bot's welcome, keyboards and commands, save a draft, then publish or restore the previous version. **Orders**, **Customers & Wallets** (with **Unmatched Bank Events** review), and **Inventory** (encrypted bulk key import) manage real commerce data, and the dashboard overview displays live KPIs and operational health alerts (no sample dataset). See the [store operations runbook](../../docs/store-operations.md) and run `npm run test:e2e:menu` or `npm run test:e2e:commerce` to exercise those flows on temporary SQLite databases.

## Local setup

The Admin Portal defaults to dark mode. Open **Settings** in the sidebar to change the theme and currency. The browser remembers your choices.

The Admin Portal defaults to Vietnamese. Use the language selector on the sign-in page or in **Settings** to switch between Vietnamese and English. The browser remembers your choice.

Use Node.js 24 and Python 3.13. From the repository root, run `make -f Makefile setup` to install dependencies. Run the following command and enter the password you want to use for Admin Web. The prompt hides what you type and prints an Argon2id hash.

```powershell
.\.venv\Scripts\python.exe -X utf8 -c "from getpass import getpass; from resellerbot_studio.admin_api.auth import hash_password; print(hash_password(getpass('Admin Web password: ')))"
```

In the root `.env`, set your login email and paste the full hash. Use the configured `OWNER_TELEGRAM_ID` to identify the store owner in the audit log.

```dotenv
OWNER_TELEGRAM_ID=<numeric Telegram ID of the store owner>
ADMIN_EMAIL=<email used to sign in>
ADMIN_PASSWORD_HASH=<full Argon2id hash from the command>
ADMIN_WEB_ORIGIN=http://127.0.0.1:3000
```

Start the API and web app in separate terminals from the repository root:

```powershell
make -f Makefile api
make -f Makefile web
```

Open [Admin Web](http://127.0.0.1:3000/login). Sign in with `ADMIN_EMAIL` and the password you entered at the prompt. The default internal API address is `http://127.0.0.1:8000`. For a different API address, set `ADMIN_API_ORIGIN` in `apps/admin-web/.env.local` before running or building Next.js. For a different web origin, set `ADMIN_WEB_ORIGIN` in the root `.env` before starting the API.

## UI conventions

- Extend the dashboard navigation in `lib/admin-navigation.ts`. Keep resource screens inside the shared dashboard layout.
- Use the existing shadcn/ui theme tokens and components. Use a table for resource lists, a sheet for editing, and an alert dialog for destructive actions or changes that affect customer visibility.
- Give each resource screen loading, empty, and retry states. Show form errors next to the fields or inside the form and confirm successful writes with a toast.

Run `npm run lint`, `npm run build`, `npm run test:e2e`, `npm run test:e2e:bot-config`, `npm run test:e2e:menu`, and `npm run test:e2e:commerce` to verify changes.
