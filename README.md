# Supermax Store Telegram Bot

[Tiếng Việt](README.vi.md)

## Local setup

Install Python 3.13 and Git. Run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pre_commit install
```

On macOS or Linux, use `python3.13 -m venv .venv` and run the remaining commands with `.venv/bin/python`.

If you haven't created `.env` yet, copy `.env.example` to `.env` and set `BOT_TOKEN` to the token from BotFather. The bot uses SQLite by default and runs Alembic migrations before it starts polling.

```powershell
.\.venv\Scripts\python.exe -m supermax_store
```

## Checks before opening a pull request

Before the first commit, stage the files you plan to commit so `--all-files` can check them.

```powershell
.\.venv\Scripts\python.exe -m pre_commit run --all-files
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

If Ruff reports import or formatting issues, run these commands and review the diff before staging the changes.

```powershell
.\.venv\Scripts\python.exe -m ruff check --fix .
.\.venv\Scripts\python.exe -m ruff format .
```

Use Conventional Commits in the format `type(scope): description`. The scope is optional. Examples include `feat(bot): add language selector`, `fix(db): handle missing preferences`, and `docs: update local setup`.

## GitHub CI

The `CI` workflow runs on pull requests into `main` and on pushes to `main`. It checks each commit in a pull request. When squash merging, write the squash commit message in Conventional Commits format.

After the workflow first runs on GitHub, create a ruleset for `main` that requires pull requests and a passing `Repository checks` status check and blocks force pushes.
