import os
from pathlib import Path
import tempfile
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Cấu hình mặc định cho ứng dụng."""

    IS_VERCEL = bool(os.getenv("VERCEL"))
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-btl-python-2026")
    _default_debug = "False" if IS_VERCEL else "True"
    DEBUG = os.getenv("FLASK_DEBUG", _default_debug).lower() in ("true", "1", "yes")
    PORT = int(os.getenv("PORT", "5000"))

    DATA_DIR = BASE_DIR / "data"
    LOG_DIR = BASE_DIR / "logs"

    # Trên Vercel dùng thư mục tạm (/tmp) khi không cấu hình DB bên ngoài
    if IS_VERCEL:
        _default_db = f"sqlite:///{(Path(tempfile.gettempdir()) / 'price_tracker.db').as_posix()}"
    else:
        _default_db = f"sqlite:///{(DATA_DIR / 'price_tracker.db').as_posix()}"

    _raw_db = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or _default_db).strip()
    if _raw_db.startswith("postgres://"):
        _raw_db = _raw_db.replace("postgres://", "postgresql+psycopg2://", 1)
    elif _raw_db.startswith("postgresql://"):
        _raw_db = _raw_db.replace("postgresql://", "postgresql+psycopg2://", 1)
    elif _raw_db.startswith("sqlite:///") and _raw_db != "sqlite:///:memory:":
        _db_rel = _raw_db.replace("sqlite:///", "", 1)
        if not Path(_db_rel).is_absolute():
            _raw_db = f"sqlite:///{(BASE_DIR / _db_rel).as_posix()}"
    SQLALCHEMY_DATABASE_URI = _raw_db

    # URL tới website MockStore độc lập (trống khi chưa gắn trên Vercel)
    MOCK_STORE_URL = os.getenv("MOCK_STORE_URL", "").strip().rstrip("/")

    # Chu kỳ cập nhật giá tự động (1 - 6 giờ)
    CRAWL_INTERVAL_HOURS = max(1, min(6, int(os.getenv("CRAWL_INTERVAL_HOURS", "3"))))

    # Cấu hình Gmail SMTP
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = os.getenv("MAIL_USE_TLS", "True").lower() in ("true", "1", "yes")
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_SENDER_NAME = os.getenv("MAIL_SENDER_NAME", "Price Tracker Bot")


class TestConfig(Config):
    """Cấu hình dành cho môi trường kiểm thử (pytest)."""

    TESTING = True
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    MAIL_USERNAME = ""
    MAIL_PASSWORD = ""
