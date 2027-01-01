from flask import Flask

from app.config import Config
from app.models import db_session, init_db
from app.routes import api_bp, auth_bp, main_bp
from app.services.email_service import format_vnd
from app.services.scheduler_service import start_scheduler
from app.utils.datetime_utils import VN_TZ, format_vn_datetime
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _seed_real_catalog_snapshot() -> int:
    """Nạp nhanh kho sản phẩm thật đa sàn (Tiki/FPT/TGDĐ/ĐMX) từ data/real_catalog_seed.json khi chưa có."""
    from datetime import datetime, timezone
    import json
    from pathlib import Path
    from sqlalchemy.exc import IntegrityError
    from app.models.price_history import PriceHistory
    from app.models.product import Product
    from app.services.recommendation_service import infer_category_and_brand

    seed_path = Path(__file__).resolve().parent.parent / "data" / "real_catalog_seed.json"
    if not seed_path.exists():
        return 0
    try:
        items = json.loads(seed_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(items, list) or not items:
        return 0

    existing_urls = {row[0] for row in db_session.query(Product.url).all()}
    now = datetime.now(timezone.utc)
    added = 0
    for item in items:
        url = (item.get("url") or "").strip()
        name = (item.get("name") or "").strip()
        price = float(item.get("price") or 0)
        if not url or not name or price <= 0 or url in existing_urls:
            continue
        inferred_cat, inferred_brand = infer_category_and_brand(name)
        product = Product(
            url=url,
            name=name,
            image_url=item.get("image_url"),
            platform=item.get("platform") or "Tiki",
            category=item.get("category") or inferred_cat,
            brand=item.get("brand") or inferred_brand,
            current_price=price,
            original_price=item.get("original_price"),
            sold_count=item.get("sold_count"),
            created_at=now,
            updated_at=now,
        )
        product.price_histories.append(
            PriceHistory(price=price, recorded_at=now, note="Ghi nhận giá ban đầu")
        )
        db_session.add(product)
        existing_urls.add(url)
        added += 1

    if added:
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
            return 0
    return added


def _ensure_vercel_seed() -> None:
    """Tự động nạp tài khoản demo, sản phẩm thật đa sàn và kho MockStore khi chạy trên Vercel."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy.exc import IntegrityError
    from app.models.alert import Alert
    from app.models.price_history import PriceHistory
    from app.models.product import Product
    from app.models.user import User
    from app.services.mock_sync_service import sync_initial_catalog
    from app.services.recommendation_service import MOCK_STORE_PLATFORMS, infer_category_and_brand
    from data.seed_data import SAMPLE_PRODUCTS

    if db_session.query(Product).count() == 0:
        try:
            now = datetime.now(timezone.utc)
            demo_user = db_session.query(User).filter_by(email="demo@gmail.com").first()
            if not demo_user:
                demo_user = User(email="demo@gmail.com", is_verified=True)
                demo_user.set_password("123456")
                db_session.add(demo_user)
                db_session.flush()

            for item in SAMPLE_PRODUCTS:
                name = item["fallback_name"]
                price = float(item["fallback_price"])
                inferred_cat, inferred_brand = infer_category_and_brand(name)
                product = Product(
                    url=item["url"],
                    name=name,
                    image_url=item["fallback_image"],
                    platform=item["platform"],
                    category=inferred_cat,
                    brand=inferred_brand,
                    current_price=price,
                    original_price=item.get("fallback_original_price"),
                    sold_count=item.get("fallback_sold_count"),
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
                        price=price,
                        recorded_at=now,
                        note="Ghi nhận giá ban đầu",
                    )
                )
                db_session.add(
                    Alert(
                        user_id=demo_user.id,
                        product_id=product.id,
                        target_price=round(price * 0.90, -3),
                        reference_price=price,
                        is_active=True,
                        is_notified=False,
                    )
                )
            db_session.commit()
        except IntegrityError:
            db_session.rollback()

    real_count = (
        db_session.query(Product)
        .filter(~Product.platform.in_(MOCK_STORE_PLATFORMS))
        .count()
    )
    if real_count < 20:
        _seed_real_catalog_snapshot()

    # Sửa tự động 2 URL ảnh mẫu cũ bị 403/404 nếu DB đã tồn tại từ bản trước
    repaired = False
    for sample in SAMPLE_PRODUCTS:
        prod = db_session.query(Product).filter_by(url=sample["url"]).first()
        if prod and prod.image_url and (
            "images.fpt.shop/" in prod.image_url or "sony-wh-1000xm5-1.png" in prod.image_url
        ):
            prod.image_url = sample["fallback_image"]
            repaired = True
    if repaired:
        try:
            db_session.commit()
        except Exception:
            db_session.rollback()

    if db_session.query(Product).filter(Product.platform.in_(MOCK_STORE_PLATFORMS)).count() == 0:
        try:
            sync_initial_catalog(timeout=12)
        except Exception:
            db_session.rollback()
    db_session.remove()


def create_app(config_class=Config, start_background_scheduler: bool = True) -> Flask:
    """Application Factory khởi tạo ứng dụng Flask, CSDL, Blueprint và Scheduler."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config_class)

    init_db(app.config["SQLALCHEMY_DATABASE_URI"])
    if app.config.get("IS_VERCEL") and not app.config.get("TESTING"):
        _ensure_vercel_seed()

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)

    # Bộ lọc Jinja2 định dạng tiền tệ VNĐ và thời gian UTC+7
    app.jinja_env.filters["vnd"] = format_vnd
    app.jinja_env.filters["vn_time"] = format_vn_datetime

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db_session.remove()

    if start_background_scheduler and not app.config.get("TESTING") and not app.config.get("IS_VERCEL"):
        start_scheduler(app)

    logger.info("Ứng dụng Flask đã được khởi tạo thành công.")
    return app
