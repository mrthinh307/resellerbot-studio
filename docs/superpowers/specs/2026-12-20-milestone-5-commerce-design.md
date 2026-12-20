# Milestone 5 · Ví, đơn hàng và giao hàng tự động

**Bản đề xuất ngày 20/12/2026 · Chờ chủ dự án duyệt.** [Kế hoạch thực hiện](../plans/2026-12-20-milestone-5-commerce.md) dùng tài liệu này làm tiêu chí nghiệm thu. Các lựa chọn trong phần “Cần duyệt” là đề xuất, chưa phải quyết định của chủ dự án.

## Phạm vi đã chốt

Khách của từng bot xem số dư, biến động và lịch sử mua, nhập số lượng cùng dữ liệu cần thiết, duyệt giá và nhận đúng hàng đã mua. Chủ shop cấu hình nhận tiền, xử lý giao dịch lệch, quản lý kho, giao tay, hoàn và gửi lại hàng, theo dõi doanh thu và lãi. Áp dụng cho polling và webhook, nội dung vi/en, dữ liệu tách theo bot ngay cả khi hai bot cùng tenant. Cả cổng Admin và Telegram dùng chung nghiệp vụ Store.

- Ví duy nhất theo cặp `(bot_id, telegram_user_id)`, sổ cái chỉ ghi thêm. Hỗ trợ nạp, mua, hoàn toàn phần và điều chỉnh có lý do. Mỗi giao dịch phải truy ngược được về sự kiện hoặc người thao tác.
- Mã nạp riêng, webhook xác thực theo bot, tự cộng đúng một lần hoặc chuyển sang hàng chờ. Không dùng số dư ngân hàng sau giao dịch để suy ra số tiền nạp.
- Đơn có năm trạng thái `pending / processing / completed / failed / refunded`. Lưu bản chụp khách, sản phẩm, nguồn, số lượng, giá vốn, giá bán, lợi nhuận, yêu cầu, dữ liệu khách nhập và hàng đã giao. Giao từ nguồn, kho có sẵn hoặc giao tay qua Web và `/admin`.
- Tổng quan dùng dữ liệu thật và phân tách nguồn/tự bán. Trang Đơn hàng, Khách hàng & Ví, hàng chờ ngân hàng, Kho hàng và cài đặt ngân hàng. Màn Khách hàng của bot tách khỏi quản trị tenant toàn nền tảng.
- Milestone 6 mới cấp API key cho đại lý và xây Tổng Kho → Reseller. M5 chỉ gọi nguồn đã kết nối. Giữ `/api` hiện tại. Không thêm rút tiền, chuyển tiền giữa ví hoặc hoàn một phần.

## Cần duyệt trước khi code

| Mục | Phương án đề xuất | Tác động và lựa chọn khác |
|---|---|---|
| D1 · Thanh toán hàng số | Dùng Telegram Stars cho hàng số trong Telegram. Bổ sung gói XTR có điều kiện trong kế hoạch. Ví VND và SePay chỉ áp dụng cho phạm vi được phép dùng tiền pháp định. | Nếu chưa duyệt XTR, vẫn thực hiện phần ví, đối soát, đơn, kho, giao và Admin. Giữ nút mua hàng số bị khóa khi chạy thật. Không xem nạp ngân hàng là cách thay thế Stars. |
| D2 · Cổng nạp | SePay, JSON, HMAC-SHA256, một tài khoản hoặc VA nhận tiền riêng cho mỗi bot, một môi trường test/live tại một thời điểm. | Casso là lựa chọn thay thế nếu shop đã dùng Casso. Chỉ triển khai một cổng trong M5. Không tự cộng khi dùng chung tài khoản mà không phân định được bên nhận. |
| D3 · Khớp số tiền | Mã ví ổn định ngẫu nhiên theo bot và khách, nối thêm hậu tố riêng cho mỗi yêu cầu nạp. Khách nhập số tiền VND nguyên dương, mã đầy đủ có hiệu lực 30 phút. | Có số tiền kỳ vọng để phát hiện chuyển thiếu/thừa. Mã cũ, thiếu hậu tố, quá hạn hoặc khớp nhiều mã đều vào hàng chờ. Không tự cộng phần chênh. |
| D4 · Tiền và lợi nhuận | Ví tiền pháp định hạch toán VND nguyên. `locale_default` hiển thị VND cho vi và USD cho en, `usd_only` hiển thị USD cả hai. Giá trị trừ ví được neo vào giá VND đã chốt. | Đây là một ví với báo giá quy đổi. Nếu cần số dư USD độc lập và quyết toán bằng cent thì phải duyệt thêm thiết kế sổ đa tiền. Giá XTR do shop đặt riêng. |
| D5 · Vận hành | Hàng tự bán cũ chưa cài phương thức thì chưa cho mua. Chủ shop chọn kho hoặc giao tay và khai giá vốn. Đơn đã xác định nguồn từ chối sẽ hoàn tự động. Đơn chưa rõ kết quả phải đối soát. | Tránh giao sai hàng và hoàn khi nguồn có thể đã thu tiền. Đơn giao tay trễ được nhắc chủ shop, không tự hủy khi chưa có chính sách. |

**Lý do cần D1.** [Tài liệu chính thức của Telegram](https://core.telegram.org/bots/payments-stars) và [ràng buộc của repo](../../project-context.md#constraints-and-security) yêu cầu thanh toán bằng Stars cho hàng hóa, dịch vụ số trong bot. Các mặt hàng số từ nguồn và kho đều thuộc diện cần xem xét. Mặc định chưa phân loại thì khóa checkout. Không cho chủ shop tự gắn nhãn tùy ý để bỏ kiểm tra. Nếu toàn bộ cửa hàng bán hàng số trên Telegram, ẩn hướng dẫn nạp ngân hàng cho việc mua các mặt hàng đó. Vẫn cho xem lịch sử, số dư cũ và hỗ trợ xử lý khoản đã nhận. Không tự kích hoạt hay chuyển đổi tiền thật khi nâng cấp.

**Đầu vào còn thiếu.** Cần OpenAPI hoặc mẫu đã ẩn dữ liệu cho thao tác mua và tra cứu của `internal_source_v1`, gồm xác thực, khóa chống trùng, thời hạn hiệu lực, cấu trúc yêu cầu, kết quả thành công, xử lý chậm, từ chối và timeout. Repo mới có đọc số dư và danh mục. Chưa suy đoán đường dẫn mua. Có thể làm các phần khác độc lập, nhưng chưa nghiệm thu tích hợp nguồn này nếu thiếu hợp đồng. Không cần gửi khóa thật.

## Cách tổ chức

| Cách làm | Đánh đổi |
|---|---|
| Gọi nguồn và gửi Telegram ngay khi giữ khóa ví | Ít thành phần nhưng gọi mạng chậm giữ khóa, khó phục hồi khi nguồn đã bán mà tiến trình chết. |
| **Chọn giao dịch DB ngắn và hàng đợi bền trong chính DB** | Ghi tiền, trạng thái, tác vụ cùng giao dịch. Tiến trình xử lý nhận việc có thời hạn, gọi mạng ngoài giao dịch rồi ghi kết quả. Cần kiểm tra trùng và phục hồi khi khởi động lại. |
| Dịch vụ thanh toán và hàng đợi độc lập | Tăng hạ tầng và khối lượng vận hành. Chưa có nhu cầu tách khỏi backend hiện tại. |

Core tiếp tục xác định bot, tenant, phiên, vòng đời và khóa mã hóa. Module Store sở hữu chính sách, tiền, đơn, kho, tích hợp ngân hàng và tác vụ giao hàng. SQL chỉ ở `db/`. Router và Admin API gọi cùng dịch vụ. Webhook ngân hàng đi trực tiếp vào FastAPI qua HTTPS, kể cả khi Telegram dùng polling.

## Hợp đồng hành vi

1. **Sổ cái.** Tổng bút toán của một ví bằng số dư hiện tại, không âm. Cùng khóa và cùng dữ liệu trả cùng kết quả. Tái sử dụng khóa với dữ liệu khác bị từ chối. Không có thao tác sửa hoặc xóa bút toán, kể cả qua xóa bot hay tenant.
2. **Đơn.** Một xác nhận có hiệu lực tạo tối đa một đơn. Chỉ được gọi mua sau khi trừ ví đã commit hoặc Telegram xác nhận thanh toán. Đổi ngôn ngữ, giá hay tỷ giá sau đó không thay đổi số tiền hoàn.
3. **Kho.** Mỗi dòng bán tối đa một lần. Thiếu hàng phải trả lại toàn bộ giữ chỗ của lần thử. Hàng đã lộ cho khách không tự trở lại kho khi hoàn.
4. **Giao.** Hoàn tất khi đã lưu kết quả để khách có thể nhận trong lịch sử. Theo dõi trạng thái gửi Telegram riêng. Thử gửi lại dùng chính dữ liệu đã lưu. Không mua, xuất kho hay trừ tiền lần nữa. Có thể có tin nhắn lặp nếu Telegram đã nhận nhưng mất phản hồi.
5. **Bảo mật.** Xác minh bot và tenant từ ngữ cảnh tin cậy. Lịch sử của khách ràng buộc thêm ID Telegram. Admin Telegram chỉ hoạt động trong chat riêng với ID số của chủ bot. Bí mật và nội dung giao mã hóa khi lưu. Không hiện khóa, dữ liệu kho hay dữ liệu khách trong log, URL ứng dụng, giao diện danh sách, trace hoặc thông báo chủ shop.
6. **Báo cáo.** Không tính tiền nạp là doanh thu. Dùng ngày hoàn tất và ngày hoàn thực tế. Phản ánh vốn không thu hồi được, tách đơn đang chờ và giao thất bại, phân tách theo nguồn lúc mua. Không cộng trực tiếp VND và Stars.

## Ví dụ để duyệt

- Ví có 100.000 VND. Hai yêu cầu riêng mua 80.000 đồng cùng lúc chỉ một yêu cầu thành công. Bấm lặp cùng xác nhận vẫn ra đúng đơn ấy. Hoàn hai lần chỉ ghi một khoản 80.000 đồng.
- Yêu cầu nạp 100.000 VND nhận 90.000 VND. Hàng chờ có một dòng dù SePay gửi ba lần. Chủ shop đối soát đúng người rồi ghi có đúng 90.000 VND một lần và lưu lý do.
- Nguồn trả mã đơn đang chờ người bán. Khách thấy đang xử lý. Nếu mất kết nối sau khi trả tiền, hệ thống tra soát theo mã và khóa cũ, không gửi yêu cầu mua mới với khóa khác.
- Khách mua hai dòng kho. Telegram lỗi sau khi đã xuất. Cả hai dòng vẫn thuộc đơn cũ, khách lấy lại qua lịch sử và chủ shop có thể bấm gửi lại.
