# Website Theo Dõi Giá Sản Phẩm & Cảnh Báo Qua Gmail

Bài tập lớn môn **Lập trình Python** — Xây dựng ứng dụng web theo dõi biến động giá sản phẩm trên các sàn thương mại điện tử Việt Nam (Tiki, Thế Giới Di Động, CellphoneS, FPT Shop, Shopee, MockStore `:5001`) và tự động gửi email thông báo qua Gmail SMTP khi giá giảm chạm ngưỡng.

### Website này làm gì?
- **Theo dõi giá từ đường dẫn sản phẩm:** Dán link sản phẩm (Tiki, Thế Giới Di Động, CellphoneS, FPT Shop, Shopee, MockStore), hệ thống tự động lấy tên, hình ảnh, giá hiện tại và lưu lịch sử giá theo thời gian.
- **Bot tìm kiếm & so sánh giá đa sàn:** Gõ từ khóa (hỗ trợ tiếng Việt không dấu), bot quét song song các sàn thật để lấy 5 sản phẩm giá tốt nhất/sàn và lập bảng **So sánh giá trên mọi nền tảng**.
- **Biểu đồ & thống kê trực quan:** Vẽ biểu đồ biến động giá bằng Chart.js (múi giờ Việt Nam `UTC+7`), hiển thị giá thấp nhất, cao nhất, trung bình và xu hướng tăng/giảm.
- **Cảnh báo giảm giá qua Gmail:** Người dùng đặt giá mục tiêu hoặc `%` giảm mong muốn; bộ lập lịch nền (`APScheduler`) tự kiểm tra định kỳ và gửi email thông báo qua Gmail SMTP (có cơ chế chống gửi trùng lặp).
- **Cá nhân hóa & gợi ý thông minh:** Modal hỏi sở thích khi mới vào, lọc theo nhiều cửa hàng/danh mục, phân trang 24 SP/trang, gợi ý sản phẩm tương tự và nơi bán rẻ hơn.
- **Web bán hàng giả lập 1.000 SP (`mock_store/`, cổng `:5001`):** Mô phỏng kho 1.000 sản phẩm đa cửa hàng kèm trang `/admin` kích hoạt giảm giá trực tiếp, tự động đồng bộ sang `:5000`, gửi Gmail và hiện Toast thông báo trên giao diện.

---

## 1. Cấu trúc thư mục dự án

```text
btlpython/
├── run.py                      # Điểm khởi chạy ứng dụng Flask & APScheduler
├── requirements.txt            # Danh sách thư viện Python cần thiết
├── .env.example                # Tệp cấu hình môi trường mẫu (Gmail SMTP, CSDL, chu kỳ crawl)
├── README.md                   # Hướng dẫn cài đặt và vận hành
├── app/
│   ├── __init__.py             # Application Factory (Flask, DB, Jinja2 filter, Scheduler)
│   ├── config.py               # Cấu hình hệ thống (Config, TestConfig)
│   ├── models/                 # Các lớp mô hình SQLAlchemy (OOP)
│   │   ├── user.py             # User (băm mật khẩu Werkzeug)
│   │   ├── product.py          # Product (thông tin & thống kê min/max/avg)
│   │   ├── price_history.py    # PriceHistory (lịch sử giá theo thời gian)
│   │   └── alert.py            # Alert (ngưỡng giá/%, chống gửi lặp)
│   ├── crawlers/               # Gói thu thập dữ liệu kế thừa BaseCrawler
│   │   ├── __init__.py         # Giao diện chung get_price(url)
│   │   ├── base.py             # Lớp trừu tượng BaseCrawler & các ngoại lệ
│   │   ├── tiki.py             # TikiCrawler (API v2 + HTML fallback)
│   │   ├── thegioididong.py    # TheGioiDiDongCrawler
│   │   ├── cellphones.py       # CellphoneSCrawler
│   │   ├── fptshop.py          # FPTShopCrawler
│   │   ├── shopee.py           # ShopeeCrawler
│   │   └── mock_store.py       # MockStoreCrawler (cổng 5001)
│   ├── services/               # Tầng nghiệp vụ
│   │   ├── auth_service.py     # Đăng ký / Đăng nhập
│   │   ├── product_service.py  # Thêm URL, cập nhật giá, mô phỏng Flash Sale
│   │   ├── alert_service.py    # Đánh giá ngưỡng & chống gửi trùng lặp
│   │   ├── email_service.py    # Gửi Gmail SMTP (smtplib + email.mime)
│   │   ├── recommendation_service.py # Gợi ý SP tương tự & so sánh giá đa sàn
│   │   ├── live_search_service.py    # Bot quét tìm kiếm trực tiếp đa sàn thật
│   │   ├── mock_sync_service.py      # Đồng bộ thay đổi giá từ MockStore (:5001)
│   │   └── scheduler_service.py# Lập lịch chạy nền APScheduler
│   ├── routes/                 # Các Blueprint Flask (auth, main, api)
│   ├── templates/              # Giao diện HTML (Jinja2 + Bootstrap 5 + Chart.js)
│   ├── static/                 # CSS & JavaScript vẽ biểu đồ lịch sử giá
│   └── utils/                  # Tiện ích log, múi giờ UTC+7, chuẩn hóa tiếng Việt
├── mock_store/                 # Web bán hàng giả lập 1.000 SP (chạy độc lập cổng 5001)
│   ├── app.py                  # Flask server (:5001), trang /admin & API thay đổi giá
│   ├── catalog.py              # Sinh 1.000 SP (5 danh mục x 4 hãng x 5 mẫu x 2 cấu hình x 5 cửa hàng)
│   └── templates/              # Giao diện cửa hàng, chi tiết & quản trị giảm giá
├── data/
│   ├── seed_data.py            # Kịch bản tạo dữ liệu thực tế & mẫu cho Demo
│   └── price_tracker.db        # Cơ sở dữ liệu SQLite (tự tạo khi chạy)
├── logs/
│   └── app.log                 # Nhật ký hoạt động & lỗi crawler/scheduler
├── tests/                      # Bộ kiểm thử tự động pytest
└── docs/
    └── BAO_CAO_BTL.md          # Báo cáo tổng kết bài tập lớn
```

---

## 2. Hướng dẫn cài đặt

### Bước 1: Cài đặt thư viện
```bash
pip install -r requirements.txt
```

### Bước 2: Cấu hình môi trường (tùy chọn gửi Gmail thật)
Sao chép `.env.example` thành `.env` và điền thông tin Gmail:
```bash
copy .env.example .env
```
Trong `.env`, sử dụng **Mật khẩu ứng dụng (App Password)** 16 ký tự của Google (xem hướng dẫn tại Google Account Help) cho `MAIL_PASSWORD`.
> **Lưu ý:** Nếu chưa cấu hình `MAIL_USERNAME` / `MAIL_PASSWORD`, hệ thống tự động chạy ở chế độ **Dry-Run** (ghi nhận email mô phỏng vào `logs/app.log` và hiển thị thông báo trên giao diện web) để phục vụ kiểm thử an toàn.

### Bước 3: Khởi tạo dữ liệu thực tế và kịch bản Demo
```bash
python data/seed_data.py
```
Lệnh này sẽ:
- Tạo tài khoản demo: `demo@gmail.com` / mật khẩu `123456`.
- Thử thu thập giá thực tế từ các sàn hỗ trợ (CellphoneS, FPT Shop, Tiki, Thế Giới Di Động).
- Tạo chuỗi lịch sử giá nhiều ngày và thiết lập sẵn ngưỡng cảnh báo.

---

## 3. Hướng dẫn vận hành & trình diễn (Demo)

### Chạy đồng thời 2 ứng dụng web (App chính + MockStore)
- **Terminal 1 — Web bán hàng giả lập 1.000 SP (`:5001`):**
```bash
python mock_store/app.py
```
Truy cập `http://127.0.0.1:5001` (trang quản trị giảm giá: `http://127.0.0.1:5001/admin`).

- **Terminal 2 — Website theo dõi giá chính (`:5000`):**
```bash
python run.py
```
Truy cập trình duyệt tại: `http://127.0.0.1:5000`

### Kịch bản trình diễn (Demo) các tính năng chính:
1. **Modal hỏi nhu cầu & Đổi sở thích:** Lần đầu mở `/` hiện Modal chọn danh mục/từ khóa và 1 hoặc nhiều cửa hàng quan tâm (có nút **Bỏ qua** và nút **Đổi sở thích** trên thanh điều hướng).
2. **Lọc đa sàn, Phân trang & Tìm kiếm Bot trực tiếp:** Chọn nhiều cửa hàng, danh mục, sắp xếp theo giá, phân trang **24 SP/trang**, hỗ trợ tìm tiếng Việt không dấu, quét bot trực tiếp 5 sản phẩm giá tốt nhất/sàn và hiển thị bảng **So sánh giá trên mọi nền tảng**.
3. **Gợi ý sản phẩm tương tự:** Ở trang chủ và trang chi tiết sản phẩm (`/products/<id>`), gợi ý sản phẩm cùng danh mục/hãng/tầm giá `±25%` và làm nổi bật nơi bán rẻ hơn.
4. **Đồng bộ giảm giá trực tiếp từ MockStore (`:5001`) & Cảnh báo Gmail:**
   - Bật chế độ SP ảo và bấm **Đồng bộ 1.000 SP MockStore (:5001)** trên trang chủ.
   - Đặt ngưỡng cảnh báo Gmail cho một sản phẩm (có thể nhập trực tiếp Gmail cá nhân).
   - Sang `http://127.0.0.1:5001/admin` bấm **-15%** hoặc **-30%** → `:5000` tự đồng bộ, ghi `PriceHistory`, cập nhật biểu đồ Chart.js, gửi email cảnh báo Gmail và hiện **Toast** thông báo trực tiếp.

---

## 4. Chạy kiểm thử tự động (pytest)
```bash
python -m pytest -v
```
