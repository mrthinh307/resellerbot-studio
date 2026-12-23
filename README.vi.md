# Nền tảng ResellerBot Studio

[English](README.md)

**ResellerBot Studio** là nền tảng SaaS cho nhiều cửa hàng thiết lập và vận hành bot bán hàng trên Telegram, cho phép người dùng vào Admin Portal tự thiết lập bot từ A–Z (kết nối BotFather, tùy biến thông tin & nội dung bot, đấu nối API bot nguồn bên ngoài, quản lý danh mục, sản phẩm và đơn hàng). **SUPER MAX STORE** đóng vai trò là **Tenant #1 / Bot #1** vận hành trên nền tảng.

## Tài liệu dự án

- [Hướng dẫn cho AI agents](AGENTS.md)
- [Bối cảnh và lộ trình](docs/project-context.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Sổ tay vận hành cửa hàng](docs/store-operations.md)

## Cài đặt local

### Chạy nhanh bằng Make

Cài GNU Make, Python 3.13 và Node.js 24 rồi chạy các lệnh sau từ gốc repo. Trước khi chạy bot, điền `BOT_TOKEN` vào file `.env` ở gốc repo.

| Lệnh | Tác dụng |
| --- | --- |
| `make -f Makefile` | Hiện danh sách lệnh |
| `make -f Makefile setup` | Tạo `.venv` nếu cần và cài dependencies cho cả hai ứng dụng |
| `make -f Makefile bot` | Chạy bot Telegram trong terminal hiện tại |
| `make -f Makefile api` | Chạy API quản trị cho Admin Web |
| `make -f Makefile web` | Mở Admin Web tại `http://127.0.0.1:3000/dashboard` |
| `make -f Makefile test-file FILE=test_language.py` | Chạy một file test backend trên SQLite tạm |
| `make -f Makefile test` | Chạy toàn bộ test backend trên SQLite tạm |
| `make -f Makefile test-postgres` | Chạy toàn bộ test backend trên PostgreSQL dành riêng cho kiểm thử |
| `make -f Makefile check` | Chạy kiểm thử Python, Ruff và lint frontend |
| `make -f Makefile build` | Build Admin Web |

Dùng `-f Makefile` khi chạy MinGW Make trong thư mục có ký tự tiếng Việt. Để dùng cổng 3001, đặt `ADMIN_WEB_ORIGIN=http://127.0.0.1:3001` cho API rồi chạy `make -f Makefile web PORT=3001`.

### Backend Python

Cài Python 3.13 và Git. Chạy các lệnh sau từ thư mục gốc của repo trong PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -X utf8 -m pip install -e ./apps/platform-backend -r apps/platform-backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m pre_commit install
```

Trên macOS hoặc Linux, dùng `python3.13 -m venv .venv` và chạy các lệnh tiếp theo bằng `.venv/bin/python`.

Khi nâng cấp bản cài đặt hiện có, gỡ gói `telebot-studio` khỏi môi trường ảo, chạy lại lệnh cài đặt ở trên và chuyển các lệnh khởi động tùy chỉnh sang `resellerbot_studio`.

Nếu chưa có `.env`, sao chép `.env.example` thành `.env` ở gốc repo rồi điền `DATABASE_URL` (PostgreSQL / NeonDB), `APP_ENCRYPTION_KEY` và `BOT_TOKEN` từ BotFather. Bot áp dụng migration Alembic của backend trước khi bắt đầu polling.

```powershell
.\.venv\Scripts\python.exe -m resellerbot_studio
```

### Admin Web

Cài Node.js 24 và làm theo [hướng dẫn Admin Web](apps/admin-web/README.md) để thiết lập đăng nhập Admin Portal và quản lý bot, danh mục.

## Cấu hình menu

Chọn bot rồi mở **Cấu hình Bot → Menu bot**. Chọn mẫu hoặc bắt đầu từ menu trống, chỉnh lời chào VI/EN, bàn phím nhanh, menu nội tuyến và danh sách lệnh. **Lưu nháp** để chỉnh tiếp, **Xuất bản** để áp dụng, hoặc **Khôi phục bản trước** để đưa phiên bản trước vào bản nháp. Bot mới chỉ yêu cầu chọn ngôn ngữ rồi gửi lời chào. Migration `0008` bảo toàn bố cục và điều kiện hiển thị của bot cũ.

Shop quản lý menu độc lập với đồng bộ sản phẩm. Nếu lệnh Telegram đang chờ cập nhật, chọn **Đồng bộ lại lệnh**. Gửi `/start` trong chat riêng để làm mới bàn phím. Xem [hướng dẫn cấu hình](docs/menu-builder.md) và chạy `npm run test:e2e:menu` trong `apps/admin-web/` để kiểm tra trình chỉnh sửa trên dữ liệu tạm.

## Ví khách hàng, đơn hàng & SePay

Milestone 5 bổ sung ví VND số nguyên 64-bit theo từng bot, nạp tiền tự động qua webhook SePay HMAC-SHA256 (mã `NP...` hiệu lực 30 phút), nhập kho key mã hóa hàng loạt, giao hàng thủ công, mua tự động từ nguồn `canboso_v2`, hoàn tiền/đối soát và trang Tổng quan với số liệu thực cùng cảnh báo vận hành. Ví VND thanh toán cho mọi sản phẩm đã cấu hình (`supplier`, `inventory`, `manual`; Telegram Stars `XTR` được bỏ qua theo quyết định D1, và mua tự động từ `internal_source_v1` tạm tắt chờ hợp đồng API xác thực). API reseller (`/api`) được lên kế hoạch cho Milestone 6.

Xem [sổ tay vận hành cửa hàng](docs/store-operations.md) để cấu hình webhook, xử lý hàng đợi đối soát và sao lưu khóa mã hóa. Chạy `npm run test:e2e:commerce` trong `apps/admin-web/` để kiểm thử toàn bộ luồng thương mại trên database tạm.

## Quản lý danh mục

Điền ID người dùng Telegram dạng số của bạn vào `OWNER_TELEGRAM_ID` trong `.env` rồi khởi động lại bot. Trong chat riêng với bot, gửi `/admin` và chọn **Danh mục**. Danh mục mới mặc định ẩn. Bấm **Công khai** khi đã sẵn sàng hiển thị cho khách. Dùng `/cancel` để hủy biểu mẫu đang nhập. Để trống cấu hình Owner nếu cần tắt quyền quản trị.

## Kiểm tra trước khi mở pull request

Trước commit đầu tiên, hãy stage các file dự định commit để `--all-files` có thể kiểm tra chúng.

```powershell
.\.venv\Scripts\python.exe -m pre_commit run --all-files
.\.venv\Scripts\python.exe apps/platform-backend/tests/run.py
```

Trong lúc sửa, thêm `-p test_language.py` để chạy riêng một file. Lệnh `make -f Makefile check` đã bao gồm toàn bộ test backend.

Để chạy PostgreSQL, đặt `TEST_DATABASE_URL` trong shell rồi thêm `--postgres` vào lệnh Python. Dùng database dành riêng cho kiểm thử vì các test sẽ xóa và tạo lại schema `public`. Lệnh đọc URL từ môi trường của tiến trình trước khi nạp test.

Nếu Ruff báo lỗi import hoặc định dạng, chạy các lệnh sau rồi xem lại diff trước khi stage.

```powershell
.\.venv\Scripts\python.exe -m ruff check --fix .
.\.venv\Scripts\python.exe -m ruff format .
```

Commit dùng Conventional Commits theo mẫu `type(scope): description`. Scope là tùy chọn. Ví dụ `feat(bot): add language selector`, `fix(db): handle missing preferences` và `docs: update local setup`.

## CI trên GitHub

Workflow `CI` chạy khi có pull request vào `main` hoặc có push lên `main`. CI chạy kiểm thử backend, lint và build Admin Web, đồng thời kiểm tra từng commit trong PR. Khi squash merge, dùng thông điệp squash theo Conventional Commits.

Sau khi workflow chạy lần đầu trên GitHub, tạo ruleset cho `main` để yêu cầu pull request, bắt buộc check `Repository checks` pass và chặn force push.
