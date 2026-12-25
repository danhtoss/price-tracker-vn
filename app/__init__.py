from flask import Flask

from app.config import Config
from app.models import db_session, init_db
from app.routes import api_bp, auth_bp, main_bp
from app.services.email_service import format_vnd
from app.services.scheduler_service import start_scheduler
from app.utils.datetime_utils import VN_TZ, format_vn_datetime
from app.utils.logger import get_logger

logger = get_logger(__name__)


def create_app(config_class=Config, start_background_scheduler: bool = True) -> Flask:
    """Application Factory khởi tạo ứng dụng Flask, CSDL, Blueprint và Scheduler."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config_class)

    init_db(app.config["SQLALCHEMY_DATABASE_URI"])

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)

    # Bộ lọc Jinja2 định dạng tiền tệ VNĐ và thời gian UTC+7
    app.jinja_env.filters["vnd"] = format_vnd
    app.jinja_env.filters["vn_time"] = format_vn_datetime

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db_session.remove()

    if start_background_scheduler and not app.config.get("TESTING"):
        start_scheduler(app)

    logger.info("Ứng dụng Flask đã được khởi tạo thành công.")
    return app
