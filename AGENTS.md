# Repository Guidelines

## Project Structure

Supermax Store is a Vietnamese and English Telegram bot. Read [the project context](docs/project-context.md) for the current product scope and [the architecture](docs/architecture.md) for the request flow.

- Put Telegram event handlers in `supermax_store/bot/routers/` and register routers in `bot/dispatcher.py` within the package.
- Keep Vietnamese and English interface text together in `supermax_store/bot/localization.py`. Define buttons in the adjacent `keyboards.py`.
- Keep SQLAlchemy models and database access in `supermax_store/db/`. Add a new revision under `migrations/versions/` for each schema change and preserve applied revisions.

## Local Development

Use Python 3.13. From the repository root, create the virtual environment with `py -3.13 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell. Run these commands with the environment active:

- `python -m pip install -r requirements-dev.txt` installs runtime and development dependencies.
- `python -m pre_commit install` enables local Git hooks.
- `python -m supermax_store` applies migrations and starts long polling. Set `BOT_TOKEN` in a local `.env` using `.env.example` as the template. Check for an existing polling process before starting another with the same token.

## Coding Style and Testing

Use four-space indentation, `snake_case` for functions and modules, and `PascalCase` for classes. Ruff uses a 100-character line length and checks import order. Run `python -m ruff check .` and `python -m ruff format --check .` before submitting changes.

Place unittest cases in `tests/test_*.py` and name test methods `test_*`. Simulate Telegram updates for router tests and verify migrations on a temporary SQLite database or a copy. Run the suite with `python -m unittest discover -s tests`.

## Commits and Pull Requests

Use Conventional Commits, for example `feat(bot): add Telegram onboarding and menu`. CI checks each PR commit. Follow the same convention for squash messages. Describe the behavior change and verification results in the PR, and run `python -m pre_commit run --all-files` before opening it.

## Agent Workflow and Security

Before changing code, propose the scope, affected files, and verification steps. Wait for approval and seek fresh approval if the scope expands. Update relevant documentation when behavior changes. Authorize administrators by numeric Telegram user ID. Keep tokens, customer data, and inventory secrets out of commits and logs.
