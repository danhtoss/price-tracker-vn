"""
Tập lệnh khởi tạo dữ liệu mẫu & thực tế phục vụ trình diễn (Demo):
- Tạo tài khoản demo (demo@gmail.com / 123456)
- Thử thu thập dữ liệu thực tế từ Tiki, Thế Giới Di Động, CellphoneS, FPT Shop;
  nếu bị sàn chặn hoặc mất mạng thì dùng bộ dữ liệu tham chiếu chuẩn để đảm bảo Demo luôn chạy.
- Bổ sung chuỗi lịch sử giá nhiều ngày để biểu đồ Chart.js hiển thị rõ xu hướng.
- Thiết lập sẵn cảnh báo giảm giá cho tài khoản demo.
"""

from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Config
from app.crawlers import CrawlerError, get_price
from app.models import db_session, init_db
from app.models.alert import Alert
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.models.user import User
from app.utils.logger import get_logger

logger = get_logger("seed_data")

SAMPLE_PRODUCTS = [
    {
        "url": "https://tiki.vn/apple-iphone-17-pro-max-p278628866.html",
        "fallback_name": "Apple iPhone 17 Pro Max",
        "fallback_price": 33150000.0,
        "fallback_original_price": 35990000.0,
        "fallback_sold_count": 6450,
        "fallback_image": "https://salt.tikicdn.com/cache/280x280/ts/product/85/50/d4/92da5535f827912efd1738af616cab42.jpg",
        "platform": "Tiki",
        "history_offsets": [
            (10, 35990000, "Giá niêm yết"),
            (7, 34990000, "Giảm nhẹ cuối tuần"),
            (5, 34290000, "Ưu đãi thành viên"),
            (2, 33690000, "Cập nhật định kỳ"),
        ],
    },
    {
        "url": "https://www.thegioididong.com/laptop/macbook-air-13-inch-m5-16gb-512gb",
        "fallback_name": "MacBook Air 13 inch M5 16GB/512GB",
        "fallback_price": 34890000.0,
        "fallback_original_price": 36990000.0,
        "fallback_sold_count": 8100,
        "fallback_image": "https://cdn.tgdd.vn/Products/Images/44/363474/macbook-air-13-inch-m5-16gb-512gb-vang.jpg",
        "platform": "Thế Giới Di Động",
        "history_offsets": [
            (12, 36990000, "Giá niêm yết"),
            (8, 36490000, "Cập nhật định kỳ"),
            (4, 35490000, "Khuyến mãi tựu trường"),
            (1, 34890000, "Cập nhật định kỳ"),
        ],
    },
    {
        "url": "https://cellphones.com.vn/tai-nghe-chup-tai-sony-wh-1000xm5.html",
        "fallback_name": "Tai nghe chống ồn Sony WH-1000XM5",
        "fallback_price": 6990000.0,
        "fallback_original_price": 7990000.0,
        "fallback_sold_count": None,
        "fallback_image": "https://cdn2.cellphones.com.vn/insecure/rs:fill:358:358/q:90/plain/https://cellphones.com.vn/media/catalog/product/s/o/sony-wh-1000xm5-1.png",
        "platform": "CellphoneS",
        "history_offsets": [
            (9, 7990000, "Giá niêm yết"),
            (6, 7690000, "Cập nhật định kỳ"),
            (3, 7290000, "Giảm giá cuối tuần"),
            (1, 6990000, "Cập nhật định kỳ"),
        ],
    },
    {
        "url": "https://fptshop.com.vn/dien-thoai/samsung-galaxy-s24-ultra",
        "fallback_name": "Samsung Galaxy S24 Ultra 5G 256GB",
        "fallback_price": 25990000.0,
        "fallback_original_price": 29450000.0,
        "fallback_sold_count": None,
        "fallback_image": "https://images.fpt.shop/unsafe/fit-in/585x390/filters:quality(90):fill(white)/fptshop.com.vn/Uploads/Originals/2024/1/18/638411675803888169_samsung-galaxy-s24-ultra-xam-1.jpg",
        "platform": "FPT Shop",
        "history_offsets": [
            (11, 28990000, "Giá mở bán"),
            (7, 27990000, "Cập nhật định kỳ"),
            (3, 26990000, "Ưu đãi thanh toán"),
            (1, 25990000, "Cập nhật định kỳ"),
        ],
    },
]


def seed():
    init_db(Config.SQLALCHEMY_DATABASE_URI)
    now = datetime.now(timezone.utc)

    # 1. Tạo tài khoản demo
    demo_email = "demo@gmail.com"
    demo_user = db_session.query(User).filter_by(email=demo_email).first()
    if not demo_user:
        demo_user = User(email=demo_email, is_verified=True)
        demo_user.set_password("123456")
        db_session.add(demo_user)
        db_session.commit()
        logger.info("Đã tạo tài khoản demo: %s / 123456", demo_email)

    # 2. Thu thập dữ liệu thực tế hoặc dùng fallback + bổ sung lịch sử giá
    for item in SAMPLE_PRODUCTS:
        product = db_session.query(Product).filter_by(url=item["url"]).first()
        if product:
            continue

        try:
            crawled = get_price(item["url"])
            name = crawled.name
            price = crawled.price
            image_url = crawled.image_url or item["fallback_image"]
            platform = crawled.platform
            note_now = "Thu thập thực tế hôm nay"
            logger.info("Thu thập thực tế thành công: %s - %.0f₫", name, price)
        except CrawlerError as exc:
            logger.warning(
                "Không thể thu thập trực tiếp %s (%s). Dùng dữ liệu tham chiếu.",
                item["platform"],
                exc,
            )
            name = item["fallback_name"]
            price = item["fallback_price"]
            image_url = item["fallback_image"]
            platform = item["platform"]
            note_now = "Dữ liệu khởi tạo (Demo)"

        from app.services.recommendation_service import infer_category_and_brand

        inferred_cat, inferred_brand = infer_category_and_brand(name)
        product = Product(
            url=item["url"],
            name=name,
            image_url=image_url,
            platform=platform,
            category=inferred_cat,
            brand=inferred_brand,
            current_price=price,
            created_at=now - timedelta(days=12),
            updated_at=now,
        )
        db_session.add(product)
        db_session.flush()

        for days_ago, hist_price, note in item["history_offsets"]:
            db_session.add(
                PriceHistory(
                    product_id=product.id,
                    price=float(hist_price),
                    recorded_at=now - timedelta(days=days_ago),
                    note=note,
                )
            )

        db_session.add(
            PriceHistory(
                product_id=product.id,
                price=float(price),
                recorded_at=now,
                note=note_now,
            )
        )

        # Đặt sẵn cảnh báo giảm 10% so với giá hiện tại cho tài khoản demo
        target = round(price * 0.90, -3)
        db_session.add(
            Alert(
                user_id=demo_user.id,
                product_id=product.id,
                target_price=target,
                reference_price=price,
                is_active=True,
                is_notified=False,
            )
        )
        db_session.commit()

    logger.info("Hoàn tất khởi tạo dữ liệu mẫu & thực tế!")


if __name__ == "__main__":
    seed()
