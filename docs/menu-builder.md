# Thiết lập menu cho từng bot

Chọn đúng bot ở thanh bên rồi mở **Cấu hình Bot → Menu bot**. Tên bot ở đầu trang cho biết cấu hình nào sẽ được cập nhật. Có thể kích hoạt bot với menu trống. Khách lần đầu chọn ngôn ngữ rồi nhận lời chào. Nếu đã bật yêu cầu tham gia kênh, khách cần hoàn tất bước đó trước.

## Từ mẫu đến bản đang chạy

1. Trong **Mẫu menu**, chọn **Trống**, **Cửa hàng cơ bản**, **Cửa hàng đầy đủ** hoặc **Hỗ trợ**. Mẫu thay thế bố cục và lệnh trong trình chỉnh sửa, giữ nội dung lời chào hiện tại.
2. Trong **Lời chào**, chọn **Tùy chỉnh** và nhập hai bản VI, EN. Ví dụ tiếng Việt là “Chào {first_name}, chào mừng bạn đến {shop_name}!” và tiếng Anh là “Hi {first_name}, welcome to {shop_name}!”. Có thể chèn thêm `{tagline}` và `{username}`. Username có thể trống. Ảnh bìa, tên shop và thông điệp giới thiệu lấy từ cài đặt cửa hàng đã lưu.
3. Bật **Bàn phím nhanh** để hiện các hàng nút dưới ô nhập. Bật **Menu nội tuyến** để mở các nút trong tin nhắn bằng `/menu`. Bật **Hiện ngay sau lời chào** nếu muốn bot gửi thêm menu này sau `/start`.
4. Chọn **Tạo nút đầu tiên** để bật bàn phím đang trống. Đặt nhãn cho cả hai ngôn ngữ và chọn hành động. Kéo tay nắm hoặc mở menu dấu ba chấm để di chuyển, ẩn, nhân bản hoặc xóa nút. Khi nhân bản nút nhanh, đặt nhãn mới cho cả hai ngôn ngữ trước khi thêm bản sao.
5. Trong **Lệnh**, dùng mũi tên lên hoặc xuống để sắp xếp. Bấm vào tên lệnh để sửa mô tả VI và EN.
6. Trong **Xem trước Telegram**, xem riêng từng màn hình `/start`, `/menu` và **Lệnh**. Trên điện thoại, nhấn biểu tượng con mắt cạnh nút lưu. Bấm thử nút để đọc nội dung, xem liên kết hoặc tên hành động. Đây là mô phỏng tại chỗ, không gửi tin cho khách.
7. Chọn **Lưu nháp** để quay lại chỉnh tiếp hoặc **Xuất bản** sau khi lưu. Kiểm tra tên bot và số nút trong hộp xác nhận. Nếu có lỗi, bấm vào thông báo để chuyển đến vị trí cần sửa.

## Ví dụ cho cửa hàng

| Nút | Hành động | Khách nhận được |
| --- | --- | --- |
| 🛒 Tất cả sản phẩm | Danh sách sản phẩm | Các danh mục đang công khai của bot |
| 🎬 Giải trí | Danh mục sản phẩm | Sản phẩm trong danh mục đã chọn |
| 📚 Cách mua hàng | Gửi tin nhắn | Hướng dẫn VI hoặc EN do shop soạn |
| 🌐 Website | Mở liên kết | Liên kết HTTPS, mở trực tiếp với nút nội tuyến hoặc qua nút trong tin nhắn tiếp theo với bàn phím nhanh |

Mỗi bàn phím có tối đa 30 nút, mỗi hàng tối đa 4 nút. Nhãn dài 1–64 ký tự, tránh bắt đầu bằng dấu `/`. Telegram gửi nhãn nút nhanh dưới dạng văn bản nên các nút nhanh cần nhãn khác nhau trong từng ngôn ngữ. Nếu ẩn hoặc xóa danh mục, bot bỏ qua nút liên quan. Hãy chọn lại danh mục công khai hoặc bỏ nút trước lần xuất bản tiếp theo.

## Nút sản phẩm trên Telegram

Trong chat riêng, nhấn **Mua ngay** trên thông báo nhập kho hoặc chọn sản phẩm trong danh mục đều mở cùng một thẻ chi tiết. Sau phần mô tả, bot yêu cầu nhập số lượng, email nhận slot hoặc danh sách tài khoản tùy sản phẩm. Khách gửi trực tiếp trong chat, kiểm tra đơn rồi chọn cách thanh toán. Dùng `/cancel` để hủy.

Trong tab **Sản phẩm**, công tắc **Hiển thị sản phẩm hết hàng trên Telegram** áp dụng riêng cho bot đang chọn. Khi tắt, sản phẩm có tồn kho bằng 0 được ẩn khỏi danh sách và nút sản phẩm cũ không mở chi tiết. Bảng quản trị vẫn hiển thị sản phẩm để bạn cập nhật kho. Sản phẩm không giới hạn số lượng vẫn xuất hiện.

Trong **Danh mục → Bố cục Telegram**, bật **Tô màu theo tồn kho** để chọn màu mặc định, xanh lá, đỏ hoặc xanh dương riêng cho từng trạng thái. Xem trước rồi nhấn **Lưu bố cục**. Tắt công tắc để dùng màu mặc định của Telegram mà vẫn giữ lựa chọn của bot.

Theo cấu hình ban đầu, nút danh mục màu xanh khi còn ít nhất một sản phẩm công khai có hàng hoặc không giới hạn số lượng. Nút màu đỏ khi tất cả sản phẩm công khai đều hết hàng. Danh mục trống giữ màu mặc định. Nhấn **Cập nhật sản phẩm** để xem lại màu theo tồn kho mới nhất.

Mỗi sản phẩm chiếm một hàng. Ví dụ, trong danh mục **🎬 Giải trí**, khách thấy `🎬 Gói 30 ngày | 96k | 📦 2`. Bot dùng emoji đầu tên danh mục nếu tên sản phẩm chưa có emoji riêng. Khi hết hàng, nút hiện `❌ Gói 30 ngày | 96k | 📦 0`. Sản phẩm không theo dõi tồn kho chỉ hiện tên và giá.

Giá trên nút là giá bán của shop. Ví dụ, 50.500 VND hiển thị thành `50,5k`. Khi dùng USD, nút hiển thị giá quy đổi. Bot gửi đầy đủ tên sản phẩm, nhưng Telegram có thể rút gọn dòng dài theo chiều rộng màn hình. Nhấn vào nút để xem tên và giá đầy đủ.

## Sau khi xuất bản

- Gửi `/start` để nhận bàn phím mới hoặc gỡ bàn phím cũ. Nếu bấm nút thuộc phiên bản cũ, mở lại menu trước khi chọn. Nút URL trên các tin nhắn đã gửi vẫn trỏ đến liên kết ban đầu.
- Các lệnh `/start`, `/language`, `/menu` luôn dùng được khi gõ tay. Nếu chưa có menu nội tuyến, `/menu` hiển thị lời chào. Tắt lệnh bán hàng sẽ chặn lệnh đó khi gõ tay. Nút mở cùng chức năng được thiết lập riêng. Chỉ chủ bot có ID Telegram được cấu hình mới dùng được `/admin`.
- Trong **Bot & Nguồn**, tắt quyền API sẽ ẩn nút và chặn lệnh API. Bật lại sẽ khôi phục những vị trí đã cấu hình. Ví, lịch sử mua và API hiện là các màn hình mẫu.
- Bot đang tạm dừng nhận danh sách lệnh khi hoạt động trở lại. Nếu Portal báo chờ đồng bộ, chọn **Đồng bộ lại lệnh** hoặc đợi tiến trình chạy bot thử lại. Telegram có thể hiển thị lệnh từ phạm vi khác đã thiết lập bên ngoài nền tảng.
- Trong menu dấu ba chấm cạnh nút lưu, **Hoàn tác thay đổi chưa lưu** quay lại lần lưu gần nhất. **Bỏ bản nháp** xóa cả nháp đã lưu và thay đổi chưa lưu. **Khôi phục bản trước** đưa phiên bản liền trước vào bản nháp. Kiểm tra rồi xuất bản để áp dụng.
- Khi có xung đột phiên bản, chọn tải lại hoặc **Giữ bản tôi đang sửa**. Nếu giữ bản đang sửa, lần lưu tiếp theo sẽ thay thế bản nháp trên máy chủ. Hãy trao đổi với người cùng quản lý trước khi ghi đè.
- **Đồng bộ sản phẩm** cập nhật dữ liệu bán hàng. Shop tự quản lý lời chào, nhãn, thứ tự các nút và danh sách lệnh. Sau khi nhập hàng từ nhà cung cấp, có thể thêm nút dẫn tới danh mục trong shop.
