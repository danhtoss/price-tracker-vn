# BÁO CÁO TỔNG KẾT BÀI TẬP LỚN MÔN LẬP TRÌNH PYTHON

**Tên đề tài:** Xây dựng website theo dõi giá sản phẩm trên các sàn thương mại điện tử và gửi thông báo qua Gmail khi giảm giá.

## 1. Thông tin nhóm thực hiện

| STT | Họ và tên | Mã sinh viên | Vai trò | Nhiệm vụ chính |
| :-: | :--- | :--- | :--- | :--- |
| 1 | Nguyễn Đình Danh | 66130423 | Trưởng nhóm | Kiến trúc hệ thống, CSDL SQLAlchemy, luồng web Flask, xác thực, quản lý sản phẩm & cảnh báo, điều phối demo |
| 2 | Nguyễn Anh Quỳnh | 66133140 | Thành viên | Xây dựng gói `crawlers` theo giao diện `get_price(url)`, thu thập dữ liệu thực tế, xử lý ngoại lệ & ghi log |
| 3 | Đỗ Ngọc Tiên | 66133810 | Thành viên | Bộ lập lịch `APScheduler`, gửi email Gmail SMTP (chống gửi lặp), biểu đồ `Chart.js`, kịch bản dữ liệu giảm giá |

---

## 2. Kiến trúc hệ thống và các kiến thức Python áp dụng

1. **Lập trình hướng đối tượng (OOP):**
   - Lớp cơ sở trừu tượng `BaseCrawler` (`app/crawlers/base.py`) định nghĩa giao diện chung `get_price(url) -> ProductData` và `can_handle(url)`. Các lớp con `TikiCrawler`, `TheGioiDiDongCrawler`, `CellphoneSCrawler`, `FPTShopCrawler` kế thừa và cài đặt logic phân tích riêng cho từng sàn.
   - Các mô hình dữ liệu `User`, `Product`, `PriceHistory`, `Alert` (`app/models/`) đóng gói thuộc tính và phương thức nghiệp vụ (`set_password()`, `get_price_stats()`, `should_trigger()`, `mark_notified()`).
2. **Chia tách module rõ ràng:** Phân chia theo tầng `models/`, `crawlers/`, `services/`, `routes/`, `utils/`, `tests/`.
3. **Xử lý ngoại lệ và ghi nhật ký:** Phân cấp ngoại lệ `CrawlerError` (`InvalidURLError`, `UnsupportedPlatformError`, `NetworkOrBlockedError`, `ParseProductError`) và ghi log xoay vòng qua `RotatingFileHandler` vào `logs/app.log`.
4. **Cơ sở dữ liệu & Lập lịch chạy nền:** SQLite + SQLAlchemy 2.0; `APScheduler` (`BackgroundScheduler`) kiểm tra giá định kỳ 1–6 giờ/lần (`CRAWL_INTERVAL_HOURS`).
5. **Gửi email qua Gmail SMTP & Chống gửi lặp:** Sử dụng `smtplib` + `email.mime`, kết hợp kiểm tra `alert.should_trigger(current_price)` để không gửi trùng email khi giá chưa giảm thêm.

---

## 3. Kết quả thực nghiệm & Kiểm thử

- **Thu thập dữ liệu thực tế (`python data/seed_data.py`):**
  - Thu thập thành công dữ liệu thực tế từ **CellphoneS** (`Tai nghe Bluetooth chụp tai Sony WH-1000XM5 - 6.300.000₫`) và **FPT Shop** (`Samsung Galaxy S24 Ultra 5G - 23.450.000₫`).
  - Các trường hợp bị sàn chặn (HTTP 403) hoặc đường dẫn thay đổi (HTTP 404) được bắt ngoại lệ an toàn, ghi log cảnh báo và chuyển sang dữ liệu tham chiếu để đảm bảo hệ thống không bị gián đoạn.
- **Kiểm thử tự động (`python -m pytest -v`):**
  - Toàn bộ **7/7** ca kiểm thử đơn vị và tích hợp đều đạt (`PASSED`), bao gồm: chuẩn hóa giá VNĐ, định tuyến crawler theo tên miền, xử lý URL sai/không hỗ trợ, băm mật khẩu, tính toán thống kê min/max/avg, cơ chế chống gửi lặp cảnh báo và luồng web Flask/API.
