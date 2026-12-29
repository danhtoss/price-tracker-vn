from flask import Flask

from app.config import Config
from app.models import db_session, init_db
from app.routes import api_bp, auth_bp, main_bp
from app.services.email_service import format_vnd
from app.services.scheduler_service import start_scheduler
from app.utils.datetime_utils import VN_TZ, format_vn_datetime
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _ensure_vercel_seed() -> None:
    """Tự động nạp tài khoản demo, 4 SP thật mẫu (fallback) và kho MockStore khi chạy trên Vercel với DB trống."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy.exc import IntegrityError
    from app.models.alert import Alert
    from app.models.price_history import PriceHistory
    from app.models.product import Product
    from app.models.user import User
    from app.services.mock_sync_service import sync_initial_catalog
    from app.services.recommendation_service import infer_category_and_brand
    from data.seed_data import SAMPLE_PRODUCTS

    if db_session.query(Product).count() > 0:
        return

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
                    note="Dữ liệu khởi tạo (Vercel Demo)",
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
