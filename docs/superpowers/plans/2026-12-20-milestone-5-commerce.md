# Milestone 5 · Kế hoạch triển khai ví, đơn hàng và giao tự động

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task after approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Mục tiêu** — Khách mua đúng giá, nhận đúng hàng hoặc được hoàn đúng khoản đã trả. Chủ shop vận hành và đối soát được từng giao dịch theo bot.

**Kiến trúc** — Store trong backend hiện có. Dữ liệu giao dịch và tác vụ chờ cùng nằm trong DB. Polling, webhook và Admin API gọi chung nghiệp vụ. Tác vụ mua/giao ra bên ngoài chạy sau commit.

**Công nghệ** — Python 3.13, FastAPI, SQLAlchemy async, Alembic, aiogram, httpx, Fernet, PostgreSQL 16 và SQLite tạm. Admin Web dùng Node.js 24, Next.js App Router, shadcn/ui và bộ E2E hiện tại.

**Spec** — [Thiết kế ngày 20/12 và 5 quyết định cần duyệt](../specs/2026-12-20-milestone-5-commerce-design.md). **Chỉ lập kế hoạch. Chưa cấp phép sửa code, chạy migration hoặc giao dịch thật.**

## 1. Thứ tự triển khai

| Đợt | Công việc | Điều kiện qua đợt |
|---|---|---|
| A · Nền tảng | 1–4. Phân quyền, tiền, schema, sổ cái và tác vụ bền | Nâng cấp giữ dữ liệu. Kiểm thử tranh chấp đạt cả hai DB |
| B · Nhận tiền | 5–6. Cấu hình ngân hàng, yêu cầu nạp, webhook và đối soát | Phát lại sự kiện và duyệt đồng thời vẫn ghi có một lần |
| C · Đặt mua | 7–10. Kho, checkout, nguồn ngoài, Stars nếu duyệt D1 | Cả ba kiểu hàng có đường thành công, từ chối và phục hồi. Nguồn chưa rõ hợp đồng bị khóa riêng |
| D · Giao và Telegram | 11–12. Giao, hoàn, thông báo, menu khách và chủ shop | Tắt và bật lại tiến trình ở từng điểm khó vẫn bảo toàn tiền và hàng |
| E · Admin | 13–16. API vận hành, báo cáo, các trang quản lý, dữ liệu thật | Chủ shop xử lý được từ đầu đến cuối với bot đang chọn, cả vi và en |
| F · Phát hành | 17. Tích hợp, diễn tập khôi phục và tài liệu | Đạt ma trận nghiệm thu và được phép bật từng phương thức thanh toán |

**Quy ước đường dẫn.** `B/` là `apps/platform-backend/src/telebot_studio/`, `M/` là `apps/platform-backend/migrations/versions/`, `T/` là `apps/platform-backend/tests/`, `W/` là `apps/admin-web/`, `D/` là `apps/admin-web/app/dashboard/`. File trong mỗi việc là đường dẫn dự kiến tạo hoặc sửa. Khi bắt đầu, kiểm tra lại đầu nhánh và migration hiện tại. Bản kế hoạch dựa trên checkout có cả thay đổi chưa commit đến `0011_category_grid_settings`. Giữ nguyên các thay đổi này. Không sửa revision cũ, không gộp hay đẩy nhánh trong phạm vi kế hoạch.

**Quy trình Superpowers cho mỗi việc.** Sau khi duyệt, viết kiểm thử hành vi được nêu trước. Chạy riêng và xác nhận thất bại đúng nguyên nhân. Thực hiện thay đổi nhỏ nhất để đạt, chạy lại cùng các test của nơi gọi, rồi rà soát diff. Từ thư mục gốc dùng `python apps/platform-backend/tests/run.py -p <tên_file.py>` với từng file trong `T/`. Các bước kiểm tra cuối ở mục 6. Chỉ đánh dấu hoàn thành khi có kết quả thực tế.

## 2. Ràng buộc chung và rủi ro cần kiểm tra

- **Không lẫn bot.** Mỗi bảng nghiệp vụ có `bot_id NOT NULL`. Tạo `StoreScope(bot_id, tenant_id)` từ ngữ cảnh đã xác thực. Mọi repository, khóa, join, thống kê, phân trang, tác vụ và truy vấn con đều chứa bot. Admin dùng `resolve_active_bot` và đối chiếu bot trên URL với `X-Bot-Id` hoặc phiên. Yêu cầu chỉ rõ bot khi ghi tiền, không mặc định bot đầu. Cả super admin cũng chọn đích cụ thể. Kiểm tra lại tenant trong giao dịch ghi. Khách thêm điều kiện `telegram_user_id`. Không tin ID khách từ callback. Worker nhận scope từ danh sách bot nội bộ rồi xác minh lại từng bot trước khi xử lý.
- **Không rò dữ liệu.** Dùng `SecretCipher` với `APP_ENCRYPTION_KEY` cho khóa SePay, thông tin khách nhập, mã kho, hàng giao, dữ liệu đối soát nhạy cảm. Tách giá trị thường tra cứu khỏi ciphertext. Token/API key chỉ ghi, response chỉ có cờ đã cấu hình. Tắt ghi body, URL chứa key, header nhạy cảm, SQL parameters, exception chứa payload và trace E2E có bí mật. Không lưu các giá trị này trong localStorage, cache trình duyệt hoặc dữ liệu tác vụ. Chỉ giải mã ngay tại điểm cần dùng, kiểm tra bot và người nhận trước khi giải mã.
- **Không đổi thương hiệu trong code.** Nội dung lấy từ cấu hình bot. Toàn bộ nhãn, lỗi, xác nhận, thông báo, template mặc định, trạng thái rỗng và hỗ trợ có vi/en. Lỗi API trả mã ổn định. Không chuyển nguyên lỗi thô của nguồn cho người dùng.
- **Không giao hai lần.** Cơ sở dữ liệu bảo đảm mỗi tác động tài chính và cấp hàng đúng một lần. Đối với nhà cung cấp và Telegram, phân biệt yêu cầu chưa gửi, kết quả chắc chắn và kết quả chưa biết. Không giữ khóa DB trong lúc gọi mạng.
- **Không mất lịch sử.** Hiện tại `db/catalog.py` có xóa dây chuyền, quan hệ nguồn có `SET NULL` và `db/platform.py` có xóa bot. Phải có bài thử riêng cho cả ba đường này trước khi mở bán.

| Trường hợp dễ sót | Hành vi phải quan sát | Việc |
|---|---|---|
| Hai callback khác ID cho cùng màn xác nhận | Một đơn, một lần ghi nợ, một tác vụ mua | 3, 8, 12 |
| Phát lại webhook, hai admin đối soát hoặc chuyển nhầm bot | Một sự kiện, tối đa một lần ghi có đúng ví | 5, 6, 13 |
| Sập sau khi nguồn đã thu tiền, trước khi lưu phản hồi | Khôi phục theo khóa cũ hoặc khóa đơn để đối soát | 4, 9, 11 |
| Hoàn, giao tay và gửi lại xảy ra đồng thời | Chỉ chuyển trạng thái hợp lệ. Không xuất thêm hàng hoặc gửi sau khi hoàn | 7, 11 |
| Đổi bot, xóa sản phẩm, đổi nguồn hoặc tỷ giá trong lúc mua | Không dùng dữ liệu mới để sửa đơn cũ hay trả hàng sang bot khác | 1, 2, 8, 15, 16 |

## 3. Mô hình dữ liệu dự kiến

Tên revision dưới đây dựa trên đầu hiện tại. Dùng ID nội bộ và khóa duy nhất `(bot_id, id)` cho các bảng được tham chiếu, khóa ngoại ghép có `bot_id` cho quan hệ nghiệp vụ. Cặp ví là ngoại lệ dùng khóa chính ghép trực tiếp. Dùng thời điểm UTC, tiền VND nguyên có dấu 64 bit, ràng buộc chống tràn ở cả lớp tính toán và lúc ghi. Thêm chỉ mục theo truy vấn thực tế.

| Revision và bảng | Cột và bất biến chính |
|---|---|
| `0012_store_ledger` · `bot_wallets` | PK `(bot_id, telegram_user_id)`, `balance_vnd >= 0`, `deposit_code` ngẫu nhiên duy nhất trong bot, thời điểm cập nhật, số thứ tự bút toán cuối. Khởi tạo lười ở lần dùng đầu tiên, khách có sẵn xuất hiện cả khi chưa có ví. |
| `0012` · `wallet_transactions` | Chủ ví, `kind` trong `deposit/purchase/refund/adjustment`, `delta_vnd != 0`, `balance_after_vnd`, số thứ tự trên ví, `idempotency_key`, dấu nhận dạng yêu cầu, liên kết nghiệp vụ, người thực hiện, lý do, thời gian. Unique theo bot và khóa, theo ví và số thứ tự. Cấm sửa, xóa bằng trigger cả PostgreSQL và SQLite. |
| `0012` · `store_audit_events` | Sự kiện chỉ thêm, actor loại hệ thống, quản trị web hoặc chủ bot Telegram kèm ID, thao tác, loại và ID đối tượng, mã lý do, biến động cho phép, thời gian. Không lưu payload tự do chưa lọc. |
| `0013_store_orders` · `catalog_products`, `supplier_sources` | Bổ sung định danh ghép cần cho FK, `fulfillment_mode` (supplier, inventory, manual, unconfigured), `unit_cost_vnd` cho hàng tự bán, phân loại thanh toán. Không dùng `pricing_mode=manual` để suy ra giao tay. Sản phẩm mất liên kết nguồn không thành hàng tự bán. |
| `0013` · `checkout_sessions` | Mã ngẫu nhiên, khách, chat và prompt, bước, sản phẩm và phiên bản báo giá, số lượng, yêu cầu đã chuẩn hóa, dữ liệu mã hóa, tỷ giá, tổng, hạn và trạng thái đã dùng. Một luồng nhập đang hiệu lực cho mỗi khách/bot, vô hiệu hóa nút cũ khi sửa. |
| `0013` · `orders` | Mã đơn duy nhất theo bot, khóa xác nhận duy nhất, ID khách, ID gốc và tên song ngữ của sản phẩm, loại giao, loại nguồn, `source_id` và mã hàng ngoài tại lúc đặt, lượng mua, vốn dự kiến/thực, giá bán đơn vị và tổng, lãi, tỷ giá, tiền thanh toán, phương thức, locale, schema `purchase_requirements` và câu trả lời mã hóa, hàng giao mã hóa, trạng thái, mã lỗi, thời điểm thu/hoàn/giao, phiên bản. Chỉ mục theo bot + khách/trạng thái/nguồn + thời gian + ID. |
| `0013` · `inventory_items` | Bot, sản phẩm, mã lô nhập, ciphertext, dấu HMAC chống nhập trùng theo bot, vốn, `available/reserved/sold`, tham chiếu checkout hoặc đơn và hạn giữ. Khi reserved có đúng một chủ giữ, khi sold phải gắn đơn. Chỉ mục `(bot_id, product_id, status, id)`. Mỗi dòng là một đơn vị. |
| `0013` · `supplier_purchases`, `store_jobs` | Mỗi đơn nguồn có một bản ghi mua, khóa gửi nguồn ổn định, phiên bản cấu hình nguồn, mã đơn ngoài, dấu yêu cầu, kết quả và lịch đối soát. Job gồm loại, ID đối tượng, khóa sự kiện duy nhất theo bot, thời điểm thử, số lần, lease, phiên bản nhận việc, mã lỗi và trạng thái. Chỉ mục theo bot, tình trạng và thời điểm đến hạn. |
| `0014_store_banking` · `bot_bank_settings` | Một cấu hình nhận tiền theo bot, cổng, môi trường, ngân hàng, số tài khoản/VA dạng chuỗi, tên thụ hưởng, khóa webhook mã hóa, phiên bản và cờ nhận nạp. Ràng buộc duy nhất cho định danh tài khoản nhận chuẩn hóa theo môi trường, chống hai bot cùng nhận một giao dịch. |
| `0014` · `wallet_topups`, `bank_events` | Yêu cầu nạp gắn ví, khóa tạo, mã đầy đủ duy nhất, số tiền mong đợi, tài khoản nhận, hạn và trạng thái. Sự kiện có unique `(bot_id, provider, environment, provider_transaction_id)`, dấu dữ liệu ổn định, số tiền thực, thời gian, trạng thái, lý do lệch, yêu cầu/khách khớp, bút toán, người xử lý. Một yêu cầu chỉ được khớp tự động một lần. |
| `0015_store_stars` nếu duyệt D1 | Giá XTR nguyên riêng trên sản phẩm, `star_payments` liên kết checkout, đơn, payer, số Stars, charge ID duy nhất theo bot, trạng thái thu và hoàn. Một khoản thu chính mỗi đơn. Ghi nhận được cả charge bất thường để hoàn, không nhân đôi đơn. |

Liên kết từ sổ cái dùng tham chiếu nghiệp vụ bất biến, khóa chống trùng sinh từ loại và ID nghiệp vụ. Thêm ràng buộc duy nhất theo bot, loại và ID nghiệp vụ cho nạp/mua/hoàn, độc lập với khóa phía client. Bảng con không dùng FK đơn xuyên bot. Không cascade từ bot/tenant xuống số liệu tài chính. Chặn xóa bot đã phát sinh nghĩa vụ, cho phép tạm dừng. Với danh mục/sản phẩm/nguồn, chặn xóa khi còn hàng, còn giữ chỗ hoặc đơn chưa xử lý. Lưu ID gốc dạng bản chụp riêng với liên kết sống để đơn cũ đọc được sau khi xóa hợp lệ. Khóa không được tái sử dụng để suy ra quan hệ lịch sử.

## 4. Trạng thái, số tiền và đối soát

| Tình huống | Trạng thái đích | Tác động |
|---|---|---|
| Đang nhập, hủy hoặc báo giá hết hạn | Chỉ có checkout | Không ghi nợ. Giải phóng giữ chỗ hợp lệ nếu có |
| Xác nhận ví thành công | `pending` | Cùng giao dịch tạo đơn, ghi nợ, giữ đủ hàng nếu cần, tạo job hoặc hàng chờ giao tay và báo chủ |
| Worker nhận việc, nguồn chờ người bán, hoặc chưa rõ kết quả | `processing` | Lưu bước xử lý riêng. Cấm tự đổi nguồn, mua mới hay hoàn khi chưa xác định kết quả |
| Đã có hàng hoặc bằng chứng kích hoạt | `completed` | Chốt vốn, lưu kết quả, chuyển hàng giữ sang đã bán, mở lịch sử và xếp lịch thông báo |
| Từ chối trước khi thu hoặc nguồn xác nhận thất bại | `failed` | Không thu thì dừng. Đã thu thì tạo nghĩa vụ hoàn, ghi lý do và báo chủ. Ví nội bộ có thể ghi failed → refunded trong cùng giao dịch, lưu cả hai sự kiện |
| Hoàn được xác nhận | `refunded` | Hoàn đủ theo đúng kênh, hủy việc giao còn chờ, giữ lịch sử. Chỉ trả kho khi chắc chắn chưa giao. Chặn gửi lại sau hoàn |

**Định giá đề xuất.** Dùng `Decimal` từ chuỗi gốc cho ngoại tệ, làm tròn nửa lên khi đổi một tổng về VND. `total_vnd = unit_price_vnd × quantity` sau khi chọn đúng biến thể. Với D4, `total_usd = round_half_up(total_vnd / rate, 2)`. Chốt tổng một lần, không nhân lại đơn giá USD đã làm tròn. Hiển thị rõ số VND thực trừ khi khách duyệt giá quy đổi. Không báo miễn phí nếu giá nhỏ hơn một cent. Báo giá có hạn 10 phút, lưu tỷ giá, tiền gốc và tổng. Giá hoặc điều kiện mua thay đổi trước khi thu thì báo lại. Số tiền đã thu và hoàn không tính lại. Ví dụ 3 × 19.900 VND ở tỷ giá 25.000 là 59.700 VND, tương đương 2,39 USD. Vốn USD của nguồn dùng số thực trả và tỷ giá đơn, kể cả chiết khấu. Không dùng tỷ giá hiển thị riêng của Admin để ghi sổ.

**Báo cáo.** Chọn khoảng nửa mở theo ngày Việt Nam, quy về UTC để lọc. Đếm đơn tạo trong kỳ theo trạng thái, tách số hoàn trong kỳ. Ghi doanh thu gộp tại `completed_at`, trừ tại `refunded_at` nếu đã ghi doanh thu. Đơn lỗi hoàn trước giao đóng góp 0 doanh thu. Lãi gộp = doanh thu thuần trừ vốn thực phát sinh cộng vốn đã thu hồi. Khoản vốn bị mất vẫn là chi phí kể cả khi hoàn khách. Không coi vốn chưa biết là 0. Báo riêng số đơn thiếu vốn. Tách tổng theo đơn vị, với XTR chỉ tính lãi VND khi có số quyết toán được xác nhận, hiển thị riêng XTR thu/hoàn và vốn VND trong lúc chờ.

## 5. Các việc triển khai sau khi duyệt

### Task 1 · Chốt hợp đồng, phân quyền và tiền tệ

**File** — `B/store/{__init__,scope,money,requirements}.py`, `B/config.py`, `B/admin_api/{app,store}.py`, `B/suppliers/{base,canboso,internal_source}.py`, `B/bot/localization.py`. Kiểm thử `T/test_store_policy.py`, `T/test_supplier_sync.py`, `T/test_multi_tenant_api.py`.

- [ ] Viết `test_scope_rejects_wrong_bot_and_tenant`, `test_money_rounds_order_total_once`, `test_unknown_requirements_block_checkout`. Kiểm tra cùng Telegram ID ở hai bot cùng và khác tenant, hai chế độ tiền, hai ngôn ngữ, tỷ giá đổi, giá rất nhỏ, input bool, âm, vượt giới hạn.
- [ ] Tạo `StoreScope` và hàm kiểm tra bot của phiên theo mẫu `B/admin_api/bot_menu.py`. Tách quyền chủ shop, khách, webhook đã xác thực và worker. Yêu cầu Store được bật để nhận đơn mới. Quyền xử lý giao dịch đã thu và hoàn tiền vẫn phải có khi tạm ngừng bán.
- [ ] Chốt `quote(product, quantity, language, base_currency, rate, variant) → MoneyQuote` và `normalize_requirements(provider, product_type, raw) → PurchaseRequirements`. Chỉ nhận các trường đã biết. Định danh tài khoản là thông tin định danh, không hỏi mật khẩu, OTP, mã khôi phục hoặc token của khách. Giới hạn đề xuất 1–100 đơn vị, áp dụng thêm giới hạn từng nguồn.
- [ ] Dùng `load_usd_to_vnd_rate()` và quy tắc D4, kiểm tra dữ liệu `base_currency` cũ ngoài hai giá trị hiện tại trước khi siết validation. Xác định mapping và cảnh báo khi gặp dữ liệu cũ. Không dùng float từ `parse_supplier_number` làm dữ liệu quyết toán.
- [ ] Lập bảng hợp đồng từng nguồn với ví dụ giả lập, nơi đặt khóa, mã lỗi, quy tắc replay và cách tra đơn. Xác nhận cách định giá biến thể theo tháng trước khi bật. Ghi trạng thái hỗ trợ mua bên cạnh khả năng đồng bộ công khai của mỗi adapter.

### Task 2 · Migration và lịch sử bền vững

**File** — `M/0012_store_ledger.py`, `M/0013_store_orders.py`, `M/0014_store_banking.py`, `B/db/{models,platform,catalog,bot_config}.py`. Kiểm thử `T/test_store_migrations.py`, `T/test_admin_api.py`, `T/test_bot_config_api.py`, `T/test_migration_0005.py`, `T/test_supplier_sync.py`.

- [ ] Viết `test_upgrade_from_0011_preserves_bots_catalog_and_settings` với hai tenant, sản phẩm tự bán, sản phẩm nguồn, bản ghi bị ngắt nguồn, ví chưa tồn tại. Thử DB trống và nâng cấp đồng thời Admin/bot. Kiểm tra FK sai bot bị từ chối, chỉ mục, mặc định và lệnh sửa/xóa sổ bị DB chặn.
- [ ] Thêm lần lượt các revision trong mục 3. Backfill mode supplier chỉ khi nguồn cùng bot còn hợp lệ. Còn lại `unconfigured`. Không suy ra kho thật từ `stock_quantity` cũ. Mặc định tắt thu tiền. Không tự tạo số dư từ số liệu mẫu.
- [ ] Kiểm tra tương tác với Alembic batch SQLite, FK và trigger sau khi dựng lại bảng. Cập nhật các test hiện ghim `0011` bằng một kỳ vọng head dùng chung cho kiểm thử nâng đến bản mới nhất. Giữ kỳ vọng cố định cho các mốc downgrade cụ thể.
- [ ] Thêm lỗi 409 có mã khi xóa bot, nguồn, sản phẩm hay xóa hàng loạt ảnh hưởng dữ liệu được bảo vệ. Chặn cả đường xóa dây chuyền và tenant. Thử downgrade và nâng lại chỉ trên DB tạm không có tiền thật. Khi đã có dữ liệu, dùng bản sửa tiến tới và phương án phục hồi mục 7.

### Task 3 · Ví và sổ cái nguyên tử

**File** — `B/db/{wallets,store_audit}.py`, `B/store/wallet.py`, `T/test_wallet_ledger.py`, `T/test_store_concurrency.py`.

- [ ] Viết `test_double_click_and_simultaneous_debits` và `test_retry_after_commit_and_rollback`. Hai kết nối độc lập đồng bộ tại điểm tranh chấp. Số dư đầu 100.000, hai debit 80.000 khác khóa chỉ một thành công, còn 20.000. Cùng khóa trả cùng ID. Thử đồng thời tạo ví đầu tiên và trừ tay vượt số dư.
- [ ] Xây `get_or_create_wallet(session, scope, user_id)`, `post_entry(session, scope, user_id, kind, delta_vnd, key, reference, actor, reason) → LedgerReceipt`, `balance`, `list_entries`. Repository không tự commit để dịch vụ có thể ghi cùng đơn và audit. Ràng buộc dấu tiền theo loại và kiểm tra số dư sau ghi.
- [ ] Thống nhất thứ tự khóa cho từng giao dịch. Kiểm tra scope, khóa đối tượng nguồn thao tác (checkout, sự kiện hoặc đơn), ví rồi dòng kho theo ID tăng. Khi cần nhiều khóa cùng loại, lấy theo thứ tự ổn định. PostgreSQL khóa dòng và cập nhật có điều kiện số dư đủ. SQLite giành quyền ghi trước đọc như mẫu `_lock_bot` và kiểm tra số dòng cập nhật. Không dựa vào khóa Python.
- [ ] Khóa trùng phải kiểm tra trước khi báo thiếu số dư. Dùng unique làm chốt cuối, rollback toàn bộ thay đổi khi xung đột rồi đọc lại kết quả. Cùng khóa khác dữ liệu trả 409. Mỗi điều chỉnh cần actor và lý do. Sửa nhầm bằng bút toán bù liên kết giao dịch gốc.
- [ ] Chèn lỗi giữa cập nhật ví và ghi sổ. Kỳ vọng cả hai rollback. Đối chiếu số dư từng ví với tổng bút toán từ đầu và từng `balance_after_vnd` trên cả hai DB.

### Task 4 · Xử lý tác vụ sau commit và khôi phục

**File** — `B/db/store_jobs.py`, `B/store/worker.py`, `B/bot/runtime.py`, `B/__main__.py`, `B/admin_api/app.py`. Kiểm thử `T/test_store_jobs.py`, `T/test_bot_webhook_runtime.py`.

- [ ] Viết `test_two_workers_claim_once`, `test_crash_before_and_after_external_call`, `test_expired_worker_cannot_finalize`. Kiểm tra job không xuất hiện nếu giao dịch cha rollback.
- [ ] Cung cấp `enqueue(session, scope, kind, reference, dedup_key)`, `claim(scope, now, limit)`, `finish(scope, job_id, lease_version, outcome)`. Ghi trước trạng thái đã bắt đầu gọi ngoài. Nhận việc có hạn bằng cập nhật có điều kiện, chặn kết quả từ worker mất lease. Job chỉ mang ID, không mang khóa hoặc hàng giao.
- [ ] Tích hợp vòng xử lý vào lifespan FastAPI và `MultiPollingRunner`, hỗ trợ lọc `--bot-id`. Hai tiến trình cùng chạy không nhân đôi tác động. Dừng có kiểm soát, thu hồi job quá hạn. `--legacy-env` chỉ phục vụ bot 1 khi định danh và cấu hình mã hóa hợp lệ, nếu thiếu thì đóng chức năng thanh toán và giữ luồng cũ.
- [ ] Phân loại retry theo việc. Job gửi Telegram thử lại có giới hạn, giãn cách và theo `Retry-After`. Job mua không rõ kết quả chuyển đối soát theo Task 9. Việc quá số lần thử vào hàng chờ có lý do, báo chủ và hiển thị trên Admin. Không cho job lỗi một bot làm nghẽn các bot khác.

### Task 5 · Cấu hình ngân hàng và yêu cầu nạp

**File** — `B/db/banking.py`, `B/store/topups.py`, `B/admin_api/{app,banking}.py`, `B/security/secrets.py` (tái sử dụng), `T/test_bank_settings.py`, `T/test_wallet_topups.py`.

- [ ] Viết `test_bank_key_is_write_only_and_bot_scoped`, `test_topup_code_is_unique_and_not_reused`. Bao gồm thay khóa, giữ khóa khi bỏ trống, cấu hình cũ ở tab khác, tài khoản có số 0 đầu, hai yêu cầu cùng số tiền và cùng khách trên hai bot.
- [ ] Thêm `GET/PUT /api/admin/bots/{bot_id}/bank-settings` riêng, có phiên bản chống ghi đè. Trả thông tin nhận tiền, URL webhook tạo từ public origin tin cậy và `has_webhook_secret`. Khóa nhận qua trường chỉ ghi và lưu Fernet. Thay khóa/tắt nhận nạp có xác nhận và audit. Không để PUT/reset cấu hình chung vô tình làm mất cấu hình ngân hàng.
- [ ] `create_topup(scope, user_id, expected_vnd, request_key) → TopupInstructions` sinh mã theo D3. Đề xuất tiền tố `NP`, 8 chữ số mã khách và 8 chữ số riêng cho yêu cầu, chuỗi ngẫu nhiên có kiểm tra trùng. Ràng buộc duy nhất, thử lại khi va chạm. Dùng cùng mã khi bấm lại cùng yêu cầu. Không nhúng Telegram ID.
- [ ] Cố định tài khoản/VA, kỳ vọng và hạn tại lúc tạo. Cấu hình đổi thì yêu cầu cũ cần đối soát nếu tiền về tài khoản cũ. Không tái cấp cùng mã. Tách sandbox khỏi live. Không nhận nạp mới khi cổng chưa sẵn sàng hoặc D1 không cho phép.
- [ ] Tách dữ liệu thử khỏi ví thật bằng DB thử riêng. Trên hệ thống thật, nút kiểm tra webhook chỉ báo nhận hợp lệ, không tạo bút toán hoặc sự kiện có thể duyệt thành tiền. Không chuyển tài khoản nhận sang bot khác khi còn yêu cầu hoặc sự kiện chưa đối soát.

### Task 6 · Webhook SePay và hàng chờ

**File** — `B/store/sepay.py`, `B/admin_api/{app,banking}.py`, `B/db/banking.py`, `B/store/topups.py`, `T/test_sepay_webhook.py`, `T/test_bank_review.py`.

- [ ] Viết `test_invalid_signature_never_credits`, `test_duplicate_event_parallel_replay`, `test_wrong_amount_late_or_ambiguous_goes_to_review`, `test_review_races_webhook`. Thử sửa một byte body, timestamp cũ, ID giả, replay khác chữ ký, tiền ra, sai tài khoản/VA và cùng mã gửi hai lần bằng hai giao dịch khác ID.
- [ ] Đăng ký `POST /webhooks/bank/sepay/{bot_id}`. Miễn kiểm tra Origin đúng route webhook, không miễn rộng cho Admin. Giới hạn kích thước, đọc bytes gốc, lấy duy nhất cấu hình gắn bot/tenant và xác thực `X-SePay-Signature` cùng `X-SePay-Timestamp` theo [SePay HMAC](https://developer.sepay.vn/vi/sepay-webhooks/xac-thuc). Dùng thư viện chuẩn, so sánh thời gian hằng, ngưỡng lệch đề xuất 300 giây. Sai xác thực từ chối chung và không tạo hàng chờ.
- [ ] Sau xác thực, chuẩn hóa [payload SePay](https://developer.sepay.vn/vi/sepay-webhooks/tich-hop-webhook). Nhận `id` thật, `transferType=in`, `transferAmount` nguyên dương VND, kiểm tra gateway và số tài khoản/VA. Tiền ra và bản thử không được ghi có. Mã trong `code` hoặc trích từ nội dung phải khớp duy nhất và nhất quán. Không dùng `referenceCode` có thể rỗng làm khóa duy nhất.
- [ ] Trong một giao dịch, ghi nhận sự kiện, khóa yêu cầu nạp, so khớp thời điểm chuyển theo giờ Việt Nam, trạng thái và số tiền. Đúng thì ghi có, đánh dấu đã thanh toán và enqueue thông báo. Sai hoặc không rõ thì lưu `needs_review` cùng mã lý do, không thay đổi ví. Nếu bot tạm dừng nhưng còn giao dịch đang tới, ghi nhận để đối soát. Tài khoản không thuộc bot bị cách ly, không cho ghi có thủ công vào bot sai.
- [ ] Chỉ sau commit trả HTTP 200 với `{"success":true}` cho sự kiện nhận hợp lệ, kể cả trùng hoặc chờ xử lý. Cùng ID khác dữ liệu tài chính phải đánh dấu bất thường, không ghi lần hai. DB lỗi trả 5xx để cổng thử lại. Không chờ Telegram. Cấu hình cổng chuyển cả khoản thiếu mã theo [hướng dẫn SePay](https://developer.sepay.vn/vi/sepay-webhooks/tao-webhook).
- [ ] `resolve_event(scope, event_id, decision, user_id, reason, actor, key)` khóa sự kiện còn chờ. Chỉ ghi số tiền thực nhận đã xác minh cho khách thuộc bot hoặc bác bỏ có lý do. Nếu liên kết yêu cầu thì đóng yêu cầu tương ứng. Dùng cùng khóa bút toán của sự kiện với xử lý tự động, kiểm tra giao dịch đã ghi trước mọi quyết định. Hai người xử lý đồng thời chỉ có một kết quả cuối.

### Task 7 · Kho tự bán và phân loại sản phẩm

**File** — `B/{catalog_admin,db/catalog,db/inventory,admin_api/app,admin_api/inventory,suppliers/sync}.py`, `T/test_inventory.py`, `T/test_admin_api.py`, `T/test_supplier_sync.py`.

- [ ] Viết `test_parallel_last_item`, `test_reserve_all_or_none`, `test_repeat_import_does_not_duplicate_stock` và `test_detached_source_is_not_local_stock`. Thử hai đơn lấy dòng cuối, nhập trùng trong cùng lô/khác lô, SKU sai bot và xóa danh mục còn kho.
- [ ] Mở rộng CRUD sản phẩm với phương thức giao và vốn. Chỉ cho nhập kho với hàng tự bán, cấm chuyển mode khi còn giữ chỗ/đơn không kết thúc. Nguồn đồng bộ vẫn dùng tồn từ nguồn. Hàng kho lấy số dòng available làm tồn chuẩn. Giao tay không bị coi là hết hàng vì tồn rỗng.
- [ ] `import_items(scope, product_id, lines, unit_cost_vnd, batch_key)` nhận từng dòng một đơn vị. Đề xuất tối đa 500 dòng, 4 KiB/dòng và 2 MiB/lô. Bỏ dòng rỗng, giữ ký tự có nghĩa, mã hóa từng dòng, chống trùng bằng dấu có khóa riêng ổn định. Lỗi cấu trúc từ chối lô trước ghi. Trả số lượng và số dòng lỗi, không trả nội dung. Có audit.
- [ ] `reserve(session, scope, product_id, holder, quantity)` chọn đủ dòng theo thứ tự ổn định và khóa có điều kiện. Holder là đơn đã trừ ví hoặc checkout đang chờ Stars. Khi thu Stars, chuyển giữ chỗ sang đơn cùng giao dịch. Chỉ chủ giữ hiện tại mới được giải phóng và chỉ đơn đã thu mới được xuất. Thiếu một dòng phải rollback toàn bộ. Không giải phóng theo đồng hồ nếu đã thu hoặc đang đối soát. Không xuất lại dòng đã bán.

### Task 8 · Xác nhận đơn và thanh toán ví

**File** — `B/store/{checkout,orders}.py`, `B/db/{checkout,orders}.py`, `T/test_checkout.py`, `T/test_store_concurrency.py`.

- [ ] Viết `test_confirm_twice_returns_same_order`, `test_expired_foreign_or_repriced_quote_cannot_charge`, `test_out_of_stock_rolls_back_debit`. Phát lại sau khi commit, bấm song song từ hai thiết bị, dùng phiên của người khác, sửa số lượng sau xác nhận và tắt module giữa chừng.
- [ ] `start_checkout(scope, user_id, product_id)` tạo phiên, `set_quantity` và `answer_requirement` cập nhật có phiên bản theo bot, khách, prompt và bước. `build_confirmation` tạo mã xác nhận dùng chung cho mọi lần bấm lại trên cùng báo giá. Không dùng callback ID hoặc mã update làm khóa đơn.
- [ ] `confirm_wallet_purchase(scope, user_id, confirmation_id) → OrderReceipt` khóa phiên, nhận biết đơn đã tạo trước khi kiểm tra lại hạn hoặc số dư. Xác minh bot, người mua, hàng và danh mục còn mở, phân loại thanh toán, giá, biến thể, số lượng, tồn, mode, nguồn và dữ liệu bắt buộc. Dữ liệu thay đổi thì yêu cầu duyệt lại. Chặn ví VND với hàng số trong Telegram.
- [ ] Trong một transaction tạo đơn `pending` cùng snapshot, ghi nợ đúng một lần, giữ đủ kho khi cần, đánh dấu phiên đã dùng, tạo job đúng nhánh và sự kiện cho chủ bot. Thiếu số dư, SKU không hỗ trợ hoặc lỗi bất kỳ trước commit thì không gọi nguồn và không ghi nợ. Đơn giao tay ở hàng chờ đã thanh toán. Sau commit trả mã đơn ngay.
- [ ] `get_customer_order(scope, user_id, order_code)` và `list_customer_orders` ràng buộc người mua cả lúc mở nội dung. Sản phẩm đổi tên hoặc bị xóa hợp lệ không phá lịch sử. Khách không nhìn thấy vốn, lãi, khóa nguồn, ID nội bộ của bot khác.

### Task 9 · Mua ở hai nguồn và đối soát

**File** — `B/suppliers/{base,canboso,internal_source,registry,__init__}.py`, `B/store/supplier_orders.py`, `B/db/{orders,bot_config}.py`, `T/test_supplier_purchase.py`, `T/test_supplier_sync.py` và `T/e2e_app_factory.py`.

- [ ] Viết fixture đã làm sạch qua mock transport và `test_same_external_key_on_retry`, `test_paid_waiting_seller_is_not_delivered`, `test_unknown_result_never_blindly_refunds`. Có ca 400, 401, 404, 409 theo từng ý nghĩa, 429, 503, timeout sau ghi, JSON hỏng, giá thực khác dự kiến, giao thiếu và đổi nguồn lúc đang mua.
- [ ] Mở rộng `SupplierAdapter.purchase(request: PurchaseRequest) → PurchaseResult`. Đầu vào gồm khóa, định danh sản phẩm ngoài, số lượng và trường đã xác minh. Kết quả chuẩn hóa `fulfilled / accepted / rejected / unknown` kèm mã ngoài, tiền thực trả, đơn vị, mã lỗi an toàn và kết quả giao. Tách khả năng tra cứu/trả lại kết quả theo từng nguồn. Chỉ cho mua với provider đã kiểm chứng, không tự dò bằng POST và không chuyển sang nguồn khác.
- [ ] Theo [CanBoSo Buyer API v2.3.0](https://canboso.com/api/swagger/) và [schema công khai](https://canboso.com/api/swagger/swagger-ui-init.js), gửi `POST /api/v2/telegram-buyer/purchase`, header `Idempotency-Key` ổn định 8–128 ký tự. Body có `key` do server giải mã ngay lúc gọi, `product_id` và trường hợp lệ. Không chuyển khóa trong URL mua. Tắt ghi log URL nhạy cảm cho cả GET hiện có.
- [ ] Ánh xạ `slot` cần `customer_email` và số lượng 1. `slot_chatgpt_business` thêm `slot_months` thuộc `allowedMonths`. `upgrade_account` cần `customer_accounts` duy nhất, đủ số lượng. Hỗ trợ `quantityFixed`, `customerEmail`, `customerAccounts` và kiểu `fields` có trong repo. Không tự suy tên field khi schema lạ.
- [ ] Đọc `order.orderCode`, trạng thái, `fulfillmentStatus`, lượng thực/bonus, `payment.amount/currency` và `delivery.accounts`. Chỉ hoàn tất khi có kết quả phù hợp. Đơn paid chờ người bán giữ `processing`. Dùng `GET /api/v2/telegram-buyer/orders` tra chính xác theo `orderCode` với header `x-buyer-key`. Lịch sử nguồn không trả lại thông tin đăng nhập đã giao. Thiếu kết quả thì khôi phục phản hồi mua cùng khóa khi nguồn bảo đảm hoặc chuyển chủ shop đối soát, không lấy đơn gần nhất làm bằng chứng.
- [ ] Với `internal_source_v1`, xác minh hợp đồng nêu trong spec, bao gồm `X-Source-Api-Key`, map `requires_customer_email/is_upgrade_account` và mặt hàng mua nhiều đơn vị. Thực hiện endpoint thật và kiểm thử hợp đồng trước khi bật. Thiếu hợp đồng thì chặn mua trước lúc thu, vẫn cho đồng bộ. Mục này chưa được đánh dấu hoàn thành nếu chỉ có mock.
- [ ] Lưu dấu yêu cầu và khóa ngoài trước khi gọi. Dùng HTTPS tới nguồn đã được xác minh, không đi theo redirect mang bí mật. Tôn trọng `Retry-After`, giới hạn theo nguồn. Từ chối chắc chắn, thiếu số dư nguồn hay hết hàng thì sang Task 11. HTTP 409 có nhiều ý nghĩa nên phải phân loại. Timeout, 5xx không rõ, xung đột khóa và trả thiếu dữ liệu thì giữ `processing` kèm cờ đối soát, hẹn kiểm tra lại có giới hạn và báo chủ. Chỉ gửi lại chính xác cùng yêu cầu/khóa trong thời gian nhà cung cấp bảo đảm. Không thử lại khi danh tính nguồn đã đổi.

### Task 10 · Thanh toán hàng số trong Telegram, có điều kiện theo D1

**File nếu duyệt** — `M/0015_store_stars.py`, `B/db/{models,star_payments}.py`, `B/store/stars.py`, `B/bot/routers/payments.py`, `B/bot/{dispatcher,middlewares,runtime,commands,localization}.py`, `B/admin_api/app.py`, `D/products/product-form.tsx`, `T/test_stars_payments.py`, `T/test_bot_webhook_runtime.py`.

- [ ] Nếu chưa duyệt D1, kiểm tra chặn mua số trên cả lệnh, menu, callback cũ và xác nhận phía server. Ghi rõ phần hàng số chưa thể mở bán. Nếu duyệt, làm các bước dưới đây theo [Telegram Stars](https://core.telegram.org/bots/payments-stars) và [Bot API](https://core.telegram.org/bots/api#refundstarpayment).
- [ ] Viết `test_precheckout_does_not_fulfill`, `test_successful_payment_replay`, `test_late_success_and_duplicate_charge`, `test_refund_reconciles_once`. Không gọi Telegram thật trong CI.
- [ ] Đặt giá XTR nguyên riêng theo sản phẩm/biến thể. Tạo invoice từ phiên có hạn, payload mờ gắn bot/khách. Xử lý `pre_checkout_query` trong 10 giây, chỉ kiểm tra cục bộ, giữ hàng hữu hạn và khóa xác nhận tránh trả nhiều lần. Đăng ký middleware đúng bot cho loại update mới và làm mới allowed updates khi đăng ký webhook/polling.
- [ ] Chỉ `successful_payment` đúng người, bot, payload, tổng, XTR và charge mới khởi tạo đơn đã thanh toán cùng job. Lưu charge ID và kết quả trong giao dịch, không trừ ví VND. Update thanh toán không bị chặn bởi bộ lọc văn bản, yêu cầu tham gia kênh hay thay đổi menu sau khi thu. Có đường ghi nhận khoản đã thu khi bot ngừng bán. Hết giữ chỗ thì thử cấp lại đủ hàng đúng một lần hoặc hoàn. Charge thứ hai khác ID cho cùng phiên phải đối soát và hoàn phần trùng.
- [ ] Hoàn qua `refundStarPayment` với ID người mua và charge gốc. Đối chiếu sự kiện hoàn hoặc lịch sử khi mất phản hồi. Chỉ đánh dấu đã hoàn sau xác nhận. Hỗ trợ `/paysupport` bằng liên hệ riêng từng bot và hướng dẫn tra cứu theo mã đơn. Kiểm tra nạp/rút XTR không đi qua số dư VND.

### Task 11 · Hoàn, giao và thông báo

**File** — `B/store/{fulfillment,refunds,notifications}.py`, `B/db/{orders,inventory,store_jobs}.py`, `B/bot/{context,messages,localization}.py`, `B/db/bot_config.py`, `T/test_fulfillment.py`, `T/test_store_concurrency.py`.

- [ ] Viết `test_refund_after_definitive_failure_once`, `test_manual_delivery_races_refund`, `test_resend_preserves_item_and_balance`, `test_telegram_failure_after_purchase_does_not_rebuy` và `test_owner_alerts_do_not_leak_delivery`.
- [ ] Tạo `complete_order(scope, order_id, result, version)`. Khóa đơn, kiểm tra chưa hoàn hoặc đang tranh chấp, lưu nội dung mã hóa, chốt vốn/lãi và đánh dấu hoàn tất cùng job gửi. Kho tự động chuyển đúng các dòng đã giữ sang sold trong cùng giao dịch. Dịch vụ kích hoạt có xác nhận hoàn thành thì lưu biên nhận thay cho key.
- [ ] `deliver_manual(scope, order_id, actor, content, key, version)` dùng chung cho Web và `/admin`. Chỉ cho đơn tự bán giao tay đã thu, xác nhận trước khi gửi, ghi audit không có nội dung. Với đơn nguồn, thao tác đối soát riêng cần mã bằng chứng, xác nhận kết quả hoặc thất bại. Không cho giao tay tùy ý để bỏ qua mua nguồn.
- [ ] `refund_order(scope, order_id, actor, reason, key, version)` chỉ xử lý khoản đã thu và đủ điều kiện. Từ chối khi đang gọi nguồn hoặc đang gửi chưa phân định. Ví ghi bút toán bù và trạng thái một lần. XTR gửi lệnh hoàn riêng và chờ xác nhận. Đơn hoàn sau giao cần cảnh báo không thể thu hồi nội dung đã nhận, lưu vốn thực bị mất và khóa gửi lại. Quá hạn chưa rõ kết quả phải hiện hàng chờ xử lý.
- [ ] Kết xuất `completion_templates` theo email, phone, custom với biến cho phép `{shop}`, `{order_code}`, `{product}`, `{email}`, `{phone}`, `{target}`. Dùng ngôn ngữ khách đã chốt, fallback song ngữ, gửi hàng thật tách khỏi template. Escape dữ liệu hoặc dùng plain text, chia theo giới hạn Telegram, đánh số phần, đánh dấu phần gửi thành công. Không chuyển dữ liệu khách vào Markdown, lệnh hay callback.
- [ ] `resend_delivery` chỉ tạo đợt gửi mới theo khóa thao tác cho đúng chủ đơn, kiểm tra lại trạng thái trước gửi. Lỗi gửi giữ `completed` kèm `delivery_status` riêng. Báo chủ bot theo `owner_order_alerts` ở các mốc mới, chờ tay, hoàn tất và lãi, lỗi/hoàn. Nạp `owner_order_alerts` vào `BotContext` và đọc lại ID số chủ bot lúc gửi. Không có owner thì hiển thị cảnh báo vận hành trên Web. Không cho bật giao tay nếu không có đường xử lý khả dụng.

### Task 12 · Telegram khách hàng và chủ shop

**File** — `B/bot/routers/{catalog,menu,checkout,wallet,orders,admin}.py`, `B/bot/{dispatcher,middlewares,keyboards,localization,context}.py`, `B/menu/actions.py` khi cần. Kiểm thử `T/test_telegram_checkout.py`, `T/test_telegram_wallet.py`, `T/test_telegram_orders.py`, `T/test_admin.py`, `T/test_catalog.py`, `T/test_language.py`, `T/test_menu_runtime.py`.

- [ ] Mô phỏng update Telegram cho cả callback cũ, menu đã publish, lệnh và quick keyboard. Thử vi/en, Store tắt, admin giả, bot khác, nhóm, nút cũ, replay, hủy, nhập sai và khởi động lại giữa các bước. Giữ menu đã publish hoạt động, không đổi danh mục mặc định 4×2 và phân trang sản phẩm 8.
- [ ] `store.wallet` và `/wallet` hiển thị số dư thật, biến động phân trang, chi tiết theo mã tham chiếu. Khi được phép, chọn Nạp → nhập số VND → xem tài khoản, mã đầy đủ dễ sao chép, số tiền, hạn → xem trạng thái hoặc tạo yêu cầu mới. Không cộng bằng nút “đã chuyển”. Thông báo sau khi webhook commit.
- [ ] Từ chi tiết sản phẩm mở Mua → chọn số lượng/biến thể → nhập dữ liệu bắt buộc → xem tổng, kênh thu, thông tin đã che → Xác nhận hoặc Hủy. Bỏ qua bước không cần. Hiển thị lý do khi hết hàng, giá đổi, thiếu tiền hoặc chờ nguồn. Liên kết prompt đúng tin trả lời, tách khỏi draft `/admin`. Nút dùng ID ngắn, không chứa dữ liệu giao hay thông tin cá nhân.
- [ ] `store.orders` hiển thị danh sách phân trang và chi tiết, trạng thái, số tiền, nội dung đã nhận theo quyền. Giữ nút quay lại đúng trang. Dùng `catalog_price` thống nhất ở bàn phím, chi tiết, xác nhận, lịch sử, thông báo. Không chuyển hướng `store.api` sang nghiệp vụ mới.
- [ ] `/admin` thêm danh sách chờ giao tay, nhận nội dung trả lời đúng prompt, xem xác nhận và hủy. Kiểm tra lại owner số ở từng bước, không cho chuyển người nhận. Đăng ký router trước bộ xử lý văn bản tổng quát của menu. Gắn dịch vụ Store đã giới hạn bot bằng middleware. Không dùng FSM bộ nhớ làm căn cứ xác nhận trừ ví.

### Task 13 · Admin API cho vận hành

**File** — `B/admin_api/{app,store,banking,inventory,orders,wallets}.py`, `B/db/{orders,wallets,banking,inventory,store_audit}.py`, `T/test_store_admin_api.py`, `T/test_multi_tenant_api.py`.

- [ ] Viết ma trận quyền cho mọi route. Bao gồm 401 chưa đăng nhập, 403 sai Origin, 404 tenant khác hoặc bot trên path khác bot đã chọn, 409 trạng thái cũ/xung đột, 422 dữ liệu sai. Thử ID thuộc bot khác ngay cả khi actor quản lý cả hai bot.
- [ ] Cài router theo mẫu `install_menu_routes`. Dùng prefix `/api/admin/bots/{bot_id}`, `Cache-Control: no-store`. Ghi có/trừ, nhập kho, giao, hoàn, đối soát, gửi lại cần khóa ổn định mỗi thao tác và kiểm tra phiên bản khi chuyển trạng thái. Khi replay hợp lệ trả kết quả cũ trước khi xét phiên bản cũ. Lưu ID actor từ phiên. Lỗi trả mã vi/en ở client.
- [ ] Danh sách áp dụng bộ lọc tại DB, phân trang có sắp xếp ổn định bằng thời gian và ID, tối đa 100 bản ghi/lần. Hiển thị dữ liệu tối thiểu. Dùng chuỗi số thập phân cho ID Telegram và số tiền kiểu 64 bit trên API mới để tránh mất độ chính xác ở trình duyệt.
- [ ] Kiểm thử response và log bằng chuỗi đánh dấu giả lập. Chỉ trả trường đầu vào cần thiết cho người có quyền giao đúng đơn khi mở chi tiết nghiệp vụ, che mặc định, ghi audit truy cập. Không trả hàng kho thô qua API danh sách, chi tiết quản trị hay chức năng gửi lại.

| Route dưới prefix | Kết quả hoặc thao tác |
|---|---|
| `GET/PUT /bank-settings` | Đọc hoặc cập nhật cấu hình riêng tại Task 5 |
| `GET /bank-events`, `GET /bank-events/{id}`, `POST /bank-events/{id}/resolve` | Lọc theo trạng thái/lý do, chọn đúng khách, ghi có hoặc từ chối |
| `GET /customers`, `GET /customers/{user_id}/wallet`, `GET /customers/{user_id}/transactions` | Tra ID số và mã ví, số dư, lịch sử, liên kết mã đơn. Dùng `user_preferences` theo bot để gồm cả khách chưa có ví |
| `POST /customers/{user_id}/adjustments` | Delta khác 0, lý do, mã tham chiếu, actor, số dư trước/sau và audit. Cấm trừ âm |
| `GET /orders`, `GET /orders/{id}` | Trạng thái, ngày, khách, nguồn/tự bán, kiểu giao, mã lỗi và cờ cần đối soát. Kèm hành động được phép |
| `POST /orders/{id}/deliver`, `/refund`, `/resend`, `/reconcile` cùng tiền tố đơn | Gọi đúng dịch vụ ở Task 9 và 11. Kiểm tra quyền và điều kiện lại khi ghi |
| `GET /inventory`, `POST /inventory/import` | Số lượng theo sản phẩm, trạng thái và lô. Kết quả nhập không phản chiếu key |
| `GET /overview` | Bộ lọc thời gian và loại nguồn dùng chung Task 14 |

### Task 14 · Báo cáo và kiểm toán

**File** — `B/db/store_reports.py`, `B/admin_api/store.py`, `T/test_store_reports.py`, `T/test_wallet_ledger.py`.

- [ ] Tạo dữ liệu giả lập với hai bot cùng khách, đơn nguồn, tự bán, đang xử lý, hoàn trước giao, hoàn ở tháng sau, vốn không thu hồi và nhiều dòng kho cùng đơn. Viết `test_report_by_event_date_and_source` và `test_wallet_reconciliation_detects_difference`.
- [ ] `overview(scope, start, end, source, timezone)` trả số đơn theo trạng thái, doanh thu gộp/thuần, vốn, lãi, số hoàn, chuỗi theo ngày, tách đơn vị và loại nguồn. Tổng hợp mỗi đơn một lần trước khi join với nhiều dòng kho hoặc sự kiện. Lọc theo nguồn lúc đặt và cùng khoảng ngày với danh sách. Trả dãy ngày có số 0 khi trống.
- [ ] Ví dụ đối chiếu VND cho một kỳ có hai đơn hoàn tất giá 100.000 và 60.000, vốn 70.000 và 20.000. Nạp 500.000 không thay đổi doanh thu 160.000 và lãi 70.000. Hoàn đơn thứ hai ở kỳ sau khi không thu hồi vốn thì kỳ sau ghi âm 60.000 doanh thu và âm 60.000 lãi. Nếu thu hồi cả vốn 20.000 thì lãi kỳ sau âm 40.000.
- [ ] Bổ sung báo cáo vận hành theo bot cho chênh sổ, khoản đã thu chưa có kết quả, job quá hạn, tồn giữ quá hạn và sự kiện chưa xử lý. Chỉ báo chênh lệch, không âm thầm ghi điều chỉnh để cân sổ.

### Task 15 · Trang quản lý và Bot Config

**File** — `W/lib/{admin-api,admin-navigation,use-paginated-resource}.ts`, `W/components/app-sidebar.tsx`, `W/lib/i18n/messages.{vi,en}.ts`, `D/bot-config/{layout,bot-config-header}.tsx`, `D/bot-config/banking/{page,bank-settings-form}.tsx`, `D/products/{product-form,product-manager,product-table}.tsx`, `D/orders/{page,order-manager,order-detail}.tsx`, `D/customers/{page,wallet-manager,wallet-detail,bank-review}.tsx`, `D/inventory/{page,inventory-manager,import-sheet}.tsx`. Kiểm thử `W/e2e/commerce.e2e.mjs` và `T/e2e_app_factory.py`.

- [ ] Đọc `W/AGENTS.md` và hướng dẫn Next cài tại `W/node_modules/next/dist/docs/` trước khi viết UI. Mở rộng harness hiện có bằng dữ liệu tạm cho hai bot, cổng và nguồn giả. Viết trước kịch bản đổi bot khi đang tải chi tiết, lỗi xác thực, gửi lặp, lỗi mạng sau khi lưu, vi/en, desktop và mobile.
- [ ] Thêm các mục dưới điều hướng Store. Tách rõ “Khách hàng & Ví” của bot khỏi trang Tenants của super admin. Dùng `adminRequestForBot`, khóa cache theo bot và query, hủy request cũ, đóng sheet và xóa draft nhạy cảm khi chuyển bot. Sau mutation làm mới dữ liệu liên quan. Không thay đổi sheet Bố cục Telegram.
- [ ] Trong Cấu hình Bot thêm trang Ngân hàng riêng, nút sao chép URL, chọn môi trường, tài khoản/VA, tên thụ hưởng, nhập khóa chỉ ghi, trạng thái đã kết nối/cấu hình và bật nhận nạp. Giải thích ảnh hưởng khi đổi tài khoản hoặc khóa. Xóa giá trị bí mật khỏi form sau lưu/đóng, không gửi lại qua PUT cấu hình chung.
- [ ] Đơn hàng có bộ lọc, chi tiết giá, lãi, mã nguồn, lỗi, dòng thời gian. Giao tay qua sheet, hoàn và gửi lại qua xác nhận nêu khách, đơn, số tiền hoặc ảnh hưởng. Hiện trạng thái chờ đối soát nguồn và hành động hợp lệ. Không có nút mua lại từ màn lỗi không rõ.
- [ ] Khách hàng & Ví có tìm kiếm, số dư, bút toán phân trang, cộng/trừ tiền kèm lý do và số dư dự kiến. Tab giao dịch ngân hàng chưa khớp hiển thị tiền kỳ vọng/thực nhận, lý do, chọn người nhận và xác nhận. Không cho sửa số tiền ngân hàng. Không hiển thị dữ liệu nhạy cảm trong URL tìm kiếm.
- [ ] Kho hàng có số còn, giữ, đã bán, nhập hàng loạt theo sản phẩm tự bán và giá vốn. Báo kết quả theo dòng bằng số thứ tự. Không khôi phục key từ cache sau đóng. Form sản phẩm thêm mode giao, vốn và giá Stars nếu duyệt. Hướng dẫn xử lý sản phẩm cũ chưa sẵn sàng.
- [ ] Toàn bộ trang có skeleton, rỗng, lỗi và thử lại, focus bàn phím, báo lỗi tại trường và toast. Khi mất phản hồi sau gửi, thử lại cùng khóa cho cùng payload và đối chiếu trạng thái trước khi khởi tạo thao tác mới.

### Task 16 · Tổng quan thật theo bot

**File** — `D/page.tsx`, `W/lib/{dashboard-preview,admin-api,currency}.ts`, `W/components/{section-cards,chart-area-interactive,data-table,currency-provider}.tsx`, `W/lib/i18n/messages.{vi,en}.ts`, `W/e2e/{commerce.e2e,bot-switcher-checks}.mjs`.

- [ ] Viết E2E kiểm tra ví dụ Task 14 qua thẻ tổng, biểu đồ và bảng. Đổi ngày, nguồn, ngôn ngữ, bot giữa request. Bot chưa có đơn thấy 0, lỗi API thấy thử lại, không hiện số liệu của bot trước.
- [ ] Gỡ `sampleOrders`, `reportingDay` cố định, thông báo mẫu và phép tính dựa trên danh sách mẫu khỏi luồng thật. Chuyển kiểu dữ liệu dùng chung ra khỏi `dashboard-preview.ts` hoặc bỏ file khi hết nơi dùng. Đọc `/overview` cho chỉ số và chuỗi ngày, `/orders` cho bảng phân trang cùng bộ lọc. Không tính tổng từ một trang đơn.
- [ ] Hiển thị All/Supplier/Own, phân biệt ngày tạo và ngày ghi nhận, ghi rõ đơn vị. Đối chiếu chi phí chưa chốt, bỏ so sánh phần trăm mẫu. Giữ hướng dẫn thiết lập khi chưa chọn bot. Rà lại test hiện có dựa vào dữ liệu mẫu.

### Task 17 · Tích hợp và phát hành có kiểm soát

**File** — `T/{test_store_end_to_end,test_store_concurrency,e2e_app_factory}.py`, `W/e2e/commerce.e2e.mjs`, `W/package.json`, `.github/workflows/ci.yml` nếu cần tích hợp thêm bước kiểm tra, `.env.example` cho tên biến mới, `README.md`, `README.vi.md`, `W/README.md`, `docs/{architecture,project-context,menu-builder,store-operations}.md`.

- [ ] Bổ sung script `npm run test:e2e:commerce` trên harness có sẵn. Chạy ma trận bên dưới trên dữ liệu tạm. Kiểm tra cả phiên bản cũ menu, trang Danh mục và đồng bộ nguồn.
- [ ] Diễn tập nâng cấp từ 0011, khởi động lại giữa mua và giao, truy hồi job, kiểm tra log đã che, đối chiếu ví, kho và tiền nguồn. Kiểm tra thời gian phản hồi webhook và hàng chờ không bị bỏ khi worker tắt.
- [ ] Viết hướng dẫn vận hành cho khóa, đăng ký URL, sandbox/live, mã nạp, đổi khóa, tra đơn mất phản hồi, hoàn theo kênh, đơn giao tay quá hạn, bảo quản và phục hồi dữ liệu. Ghi rõ giới hạn đã xác minh của mỗi nguồn. Cập nhật roadmap M6 và nhãn dữ liệu mẫu khi triển khai xong.
- [ ] Rà soát cuối theo 5 rủi ro ở mục 2. Ghi bằng chứng từng môi trường, vấn đề tồn và cổng chưa sẵn sàng. Không công bố hoàn tất M5 nếu thiếu một nhánh bắt buộc.

## 6. Ma trận nghiệm thu và lệnh kiểm tra

| Luồng | Bằng chứng bắt buộc |
|---|---|
| Nạp | Webhook đúng, trùng, đảo thứ tự, sai chữ ký, sai tiền, mã hết hạn, thiếu mã và ghi có thủ công. Mỗi khoản có tối đa một bút toán |
| Mua | Hai phiên độc lập cùng tranh số dư, cùng callback phát lại, báo giá cũ, tài khoản không đủ, khách khác bấm hộ. Không trừ hai lần hoặc âm |
| Kho | Bán nhiều dòng, tranh dòng cuối, lô lặp, hết hàng giữa chừng, hoàn sau giao. Không bán lại dòng đã cấp |
| Nguồn | Cả hai adapter có thành công, thiếu số dư, hết hàng, chờ bên bán, timeout sau thu, khôi phục, HTTP 429 và lỗi không rõ. Không dùng mã mới để thử mua lại |
| Giao | Web và `/admin` cùng giao một đơn, nhấn hoàn lúc đang gửi, khách chặn bot, chủ đổi ID. Lịch sử và gửi lại lấy cùng hàng đúng khách |
| Thanh toán số | Khi duyệt D1 thử invoice, sai payer/tổng, pre-checkout chậm, thu trùng, hoàn và hỗ trợ. Nếu chưa duyệt thì chứng minh checkout số bị chặn |
| Cô lập | Hai bot cùng tenant và một bot tenant khác, cùng Telegram ID và mã ngoài. Giả header, URL, callback, prompt, job hoặc quyền cũ không cho đọc/ghi chéo |
| Báo cáo | So sánh số DB với API và UI theo từng ngày, biên nửa đêm, nguồn, hoàn khác kỳ, vốn thiếu và bot rỗng |
| Bí mật | Dùng chuỗi kiểm thử giả để kiểm tra log, response, audit, cache, bảng kho, exception, thông báo chủ và đổi bot. Không xuất dữ liệu thật trong fixture |

**Backend** — chạy tại gốc trong venv Python 3.13. Chỉ chạy dòng PostgreSQL trên DB test riêng vì runner đặt lại DB. CI hiện có PostgreSQL 16. Không dùng SQLite để thay kết quả kiểm thử khóa PostgreSQL.

```powershell
python -X utf8 apps/platform-backend/tests/run.py
python -X utf8 apps/platform-backend/tests/run.py --postgres
python -m ruff check .
python -m ruff format --check .
python -m pre_commit run --all-files
```

**Admin Web** — tại `apps/admin-web/` với Node 24 và dependencies theo lockfile. Script commerce được tạo tại Task 17. Xem giao diện bằng bộ test trình duyệt của repo trên dữ liệu giả.

```powershell
npm run lint
npm run build
npm run test:e2e
npm run test:e2e:bot-config
npm run test:e2e:menu
npm run test:e2e:commerce
```

**Kết quả mong đợi** — mọi lệnh kết thúc mã 0, không có sai lệch sổ, không có cấp hàng hoặc hoàn trùng, không lộ khóa. Test tự động dùng mock transport, update mô phỏng và DB tạm. Xác nhận hợp đồng ngoài bằng môi trường test của nhà cung cấp khi có, không tự phát giao dịch thật.

## 7. Trình tự bật và cách dừng

1. Sao lưu DB và kiểm tra khôi phục cùng khóa mã hóa được quản lý riêng. Đối chiếu revision hiện tại. Kiểm tra dữ liệu cũ, tài khoản nhận trùng và các SKU mất nguồn.
2. Áp migration trên staging rồi đưa backend, worker, Admin Web và runtime tương thích lên cùng nhau. Tắt nhận đơn/nạp mới theo mặc định. Không khởi động hai poller cùng token. Kiểm tra đường webhook HTTPS độc lập với chế độ polling.
3. Thử trên một bot thử nghiệm có chủ shop xác nhận, kiểm tra cả khóa sai, webhook lặp, mua rồi mất phản hồi, giao và hoàn. Kiểm tra hàng chờ, số dư, vốn và lịch sử sau khi restart. Bật từng bot và từng kênh đã qua nghiệm thu khi có phê duyệt phát hành.
4. Khi có chênh lệch, tắt tạo đơn và yêu cầu nạp mới cho bot bị ảnh hưởng. Tiếp tục lưu webhook hợp lệ và khoản đã thu, đối soát việc đang chạy, không tự mua lại. Tạm dừng job có kết quả chưa rõ, giữ đường hoàn, hỗ trợ và lịch sử. Không downgrade xóa sổ hoặc phục hồi snapshot cũ đè lên giao dịch thật. Đối chiếu với ngân hàng/nguồn/Telegram trước khi mở lại.
5. Theo dõi theo bot số sự kiện chờ, thời gian chờ lớn nhất, số hoàn lỗi, job hết lease, giao thất bại và chênh số dư. Ghi mã lỗi và ID tham chiếu nội bộ, không ghi thông tin nhận hàng.

## 8. Điểm dừng để duyệt

Chỉ có hai tài liệu kế hoạch và thiết kế. Khi duyệt, xác nhận D1–D5 hoặc chỉ rõ mục cần thay. Hợp đồng `internal_source_v1` có thể bổ sung trước Task 9. Việc duyệt triển khai không đồng nghĩa cho phép chạy thanh toán thật, thay đổi DB sản xuất, commit hay push.
