# ResellerBot Studio

[Tiếng Việt](README.vi.md)

**ResellerBot Studio** is a multi-tenant SaaS platform for operating Telegram storefronts. Merchants use the Admin Portal to connect and customize their bots, sync supplier catalogs, and automate order fulfillment.

## Project documentation

- [AI agent instructions](AGENTS.md)
- [Project context and roadmap](docs/project-context.md)
- [Architecture](docs/architecture.md)
- [Store operations runbook](docs/store-operations.md)

## Local setup

### Quick commands with Make

With GNU Make, Python 3.13, and Node.js 24 installed, run these commands from the repository root. Configure the root `.env` with `BOT_TOKEN` before starting the bot.

| Command | Purpose |
| --- | --- |
| `make -f Makefile` | Show available commands |
| `make -f Makefile setup` | Create `.venv` if needed and install both apps' dependencies |
| `make -f Makefile bot` | Start Telegram polling in the current terminal |
| `make -f Makefile api` | Start the Admin API for Admin Web |
| `make -f Makefile web` | Start Admin Web at `http://127.0.0.1:3000/dashboard` |
| `make -f Makefile test-file FILE=test_language.py` | Run one backend test file on temporary SQLite |
| `make -f Makefile test` | Run the full backend suite on temporary SQLite |
| `make -f Makefile test-postgres` | Run the full backend suite on a dedicated PostgreSQL database |
| `make -f Makefile check` | Run Python tests, Ruff, and Admin Web lint |
| `make -f Makefile build` | Build Admin Web |

Use `-f Makefile` with MinGW Make in a directory with non-ASCII characters. To use port 3001, set `ADMIN_WEB_ORIGIN=http://127.0.0.1:3001` for the API and run `make -f Makefile web PORT=3001`.

### Python backend

Install Python 3.13 and Git. Run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -X utf8 -m pip install -e ./apps/platform-backend -r apps/platform-backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m pre_commit install
```

On macOS or Linux, use `python3.13 -m venv .venv` and run the remaining commands with `.venv/bin/python`.

If you are upgrading an existing checkout, uninstall the old `telebot-studio` distribution from your virtual environment, rerun the install command above, and update any custom startup commands to use `resellerbot_studio`.

Copy `.env.example` to `.env` at the repository root if needed, set `DATABASE_URL` (PostgreSQL / NeonDB) and `APP_ENCRYPTION_KEY`, and set `BOT_TOKEN` from BotFather. The bot runs the backend's Alembic migrations before it starts polling.

For deployments, supply `APP_ENCRYPTION_KEY` through an environment variable sourced from the deployment's secret store. Keep a backup of the key for data recovery.

```powershell
.\.venv\Scripts\python.exe -m resellerbot_studio
```

### Admin Web

Install Node.js 24 and follow the [Admin Web setup](apps/admin-web/README.md) to configure Admin Portal sign-in and manage bots and catalogs.

## Bot menu

Select a bot in **Bot Config → Bot menu**, choose a template or start blank, and edit the Vietnamese and English welcome, quick keyboard, inline menu and command list. **Save draft** stores your work privately. **Publish** activates it. **Restore previous** loads the last version as a draft. New bots start with a language picker and greeting only. Migration `0008` keeps existing layouts and visibility rules.

Supplier sync updates the catalog independently. If Telegram command registration is pending, use **Retry command sync**. Send `/start` in a private chat to refresh the reply keyboard. See the [operator guide](docs/menu-builder.md) for examples and limits. Run `npm run test:e2e:menu` from `apps/admin-web/` to exercise the editor on a temporary database.

## Store wallets, orders & SePay

Milestone 5 adds per-bot 64-bit integer VND wallets, SePay HMAC-SHA256 webhook top-ups (`NP...` 30-minute codes), encrypted inventory bulk import, manual delivery, automated `canboso_v2` supplier fulfillment, refunds/reconciliation, and real Dashboard Overview KPIs with health indicators. VND Wallet buys all configured products (`supplier`, `inventory`, `manual`; Telegram Stars `XTR` is skipped per D1, and `internal_source_v1` purchase stays disabled pending a verified API contract). Reseller API (`/api`) is scoped for Milestone 6.

See the [store operations runbook](docs/store-operations.md) for webhook setup, review queues, reconciliation, and backup rules. Run `npm run test:e2e:commerce` from `apps/admin-web/` to exercise the commerce flows end to end on a temporary database.

## Catalog administration

Set `OWNER_TELEGRAM_ID` in `.env` to your numeric Telegram user ID and restart the bot. In a private chat, send `/admin` and select **Categories**. A new category starts hidden. Publish it when it is ready to appear in the customer catalog. Use `/cancel` to discard a form in progress. Leaving the owner setting blank disables administration.

## Checks before opening a pull request

Before the first commit, stage the files you plan to commit so `--all-files` can check them.

```powershell
.\.venv\Scripts\python.exe -m pre_commit run --all-files
.\.venv\Scripts\python.exe apps/platform-backend/tests/run.py
```

While editing, append `-p test_language.py` to run a single file. A final `make -f Makefile check` already includes the full backend suite.

For PostgreSQL, export `TEST_DATABASE_URL` in the shell and pass `--postgres` to the runner. Use a dedicated disposable database because the fixtures drop and recreate its public schema. The runner reads the URL from the process environment before loading tests.

If Ruff reports import or formatting issues, run these commands and review the diff before staging the changes.

```powershell
.\.venv\Scripts\python.exe -m ruff check --fix .
.\.venv\Scripts\python.exe -m ruff format .
```

Use Conventional Commits in the format `type(scope): description`. The scope is optional. Examples include `feat(bot): add language selector`, `fix(db): handle missing preferences`, and `docs: update local setup`.

## GitHub CI

The `CI` workflow runs on pull requests into `main` and on pushes to `main`. It runs backend tests, Admin Web lint and build, and checks each commit in a pull request. When squash merging, write the squash commit message in Conventional Commits format.

After the workflow first runs on GitHub, create a ruleset for `main` that requires pull requests and a passing `Repository checks` status check and blocks force pushes.
