# Supermax Store Telegram Bot

[English](README.md)

## Cài đặt local

Cài Python 3.13 và Git. Chạy các lệnh sau từ thư mục gốc của repo trong PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pre_commit install
```

Trên macOS hoặc Linux, dùng `python3.13 -m venv .venv` và chạy các lệnh tiếp theo bằng `.venv/bin/python`.

Nếu chưa có `.env`, sao chép `.env.example` thành `.env` rồi điền `BOT_TOKEN` từ BotFather. Bot mặc định dùng SQLite và chạy migration Alembic trước khi bắt đầu polling.

```powershell
.\.venv\Scripts\python.exe -m supermax_store
```

## Kiểm tra trước khi mở pull request

Trước commit đầu tiên, hãy stage các file dự định commit để `--all-files` có thể kiểm tra chúng.

```powershell
.\.venv\Scripts\python.exe -m pre_commit run --all-files
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Nếu Ruff báo lỗi import hoặc định dạng, chạy các lệnh sau rồi xem lại diff trước khi stage.

```powershell
.\.venv\Scripts\python.exe -m ruff check --fix .
.\.venv\Scripts\python.exe -m ruff format .
```

Commit dùng Conventional Commits theo mẫu `type(scope): description`. Scope là tùy chọn. Ví dụ `feat(bot): add language selector`, `fix(db): handle missing preferences` và `docs: update local setup`.

## CI trên GitHub

Workflow `CI` chạy khi có pull request vào `main` hoặc có push lên `main`. Kiểm tra commit áp dụng cho các commit trong PR. Khi squash merge, dùng thông điệp squash theo Conventional Commits.

Sau khi workflow chạy lần đầu trên GitHub, tạo ruleset cho `main` để yêu cầu pull request, bắt buộc check `Repository checks` pass và chặn force push.
