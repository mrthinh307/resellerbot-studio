# Repository Guidelines

## Project Structure

This repository is evolving from the single-bot **SUPER MAX STORE** into **ResellerBot Studio**, a commercializable, multi-tenant Telegram bot platform (SaaS) built around a **Bot Core + Plug-in Modules** architecture (starting with the Store module and External Supplier API integration, with **SUPER MAX STORE** operating as Tenant #1 / Bot #1). See the [project context](docs/project-context.md) and [architecture](docs/architecture.md).

- `apps/platform-backend/` owns the Python package, requirements, Alembic migrations, FastAPI Admin API, and unittest suite.
- Inside `apps/platform-backend/src/resellerbot_studio/`, put Telegram handlers in `bot/routers/`, register them in `bot/dispatcher.py`, and keep localized text and keyboards in `bot/localization.py` and `bot/keyboards.py`.
- Keep SQLAlchemy models and database access in `src/resellerbot_studio/db/` within the backend. Append revisions under `apps/platform-backend/migrations/versions/` for schema changes and preserve applied revisions.
- `apps/admin-web/` owns the Next.js App Router, shadcn/ui components, bilingual Admin Portal UI, and npm lockfile.

## Local Development

Use Python 3.13. From the repository root, create the virtual environment with `py -3.13 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell. Run these commands with the environment active:

- `python -X utf8 -m pip install -e ./apps/platform-backend -r apps/platform-backend/requirements-dev.txt` installs the backend and development dependencies.
- `python -m pre_commit install` enables local Git hooks.
- `python -m resellerbot_studio` applies migrations and starts long polling. Set `BOT_TOKEN` in a local `.env` using `.env.example` as the template. Check for an existing polling process before starting another with the same token.

For Admin Web, use Node.js 24 and run `npm ci` and `npm run dev` from `apps/admin-web/`.

## Coding Style and Testing

Use four-space indentation, `snake_case` for functions and modules, and `PascalCase` for classes. Ruff uses a 100-character line length and checks import order. Run `python -m ruff check .` and `python -m ruff format --check .` before submitting changes.

Place Python tests in `apps/platform-backend/tests/test_*.py` and name test methods `test_*`. Simulate Telegram updates for router tests and verify migrations on temporary SQLite.

During backend edits, run the affected files from the repository root, e.g. `python apps/platform-backend/tests/run.py -p test_language.py`. Include callers' test files when changing shared code. Before handing off backend changes, run the full SQLite suite once with `python apps/platform-backend/tests/run.py` or as part of `make -f Makefile check`. CI runs the full suite with `--postgres` against its dedicated PostgreSQL service.

Run `npm run lint` and `npm run build` from `apps/admin-web/` for frontend changes.

## Commits and Pull Requests

Use Conventional Commits, for example `feat(bot): add Telegram onboarding and menu`. CI checks each PR commit. Follow the same convention for squash messages. Describe the behavior change and verification results in the PR, and run `python -m pre_commit run --all-files` before opening it.

## Agent Workflow, Platform Rules, and Security

- **Core vs. Modules**: Keep authentication, tenant management, bot lifecycle, settings, and multi-bot runtime generic inside Core; keep store-specific capabilities (catalog, supplier sync, wallet, orders) modular.
- **Strict Tenant and Bot Isolation**: Every bot-scoped table, repository method, and Admin API endpoint MUST filter by `bot_id` and verify tenant ownership (or `super_admin` authorization). Never allow cross-tenant or cross-bot data access.
- **No New Hardcoded Branding**: Never hardcode SUPER MAX STORE names, channels, or support handles in new code; read from per-bot settings (existing hardcoded copy is scheduled for removal in Milestone 3).
- **Secrets Protection**: Encrypt per-bot `BOT_TOKEN` and external supplier API keys at rest; never commit, log, or return raw secrets in API responses or client storage.
- **Approval & Documentation**: For large or complex tasks (such as multi-milestone work, schema or architectural changes, or ambiguous requirements), propose the scope, affected files, and verification steps and wait for approval before changing code; seek fresh approval if the scope expands significantly. For routine, well-scoped tasks, plan and implement directly after the user's request without waiting for a separate plan-approval step. Update relevant documentation when behavior changes. Authorize Telegram chat administrators by numeric Telegram user ID. Keep tokens, customer data, and inventory secrets out of commits and logs.
