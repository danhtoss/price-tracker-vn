import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, scoped_session, sessionmaker
from sqlalchemy.pool import NullPool


class Base(DeclarativeBase):
    """Lớp cơ sở cho tất cả các mô hình SQLAlchemy."""


db_session = scoped_session(sessionmaker(autocommit=False, autoflush=False))
_engine = None


def init_db(database_uri: str):
    """Khởi tạo engine, ràng buộc session và tạo các bảng nếu chưa tồn tại."""
    global _engine
    if database_uri.startswith("sqlite:///"):
        from pathlib import Path

        db_path = Path(database_uri.replace("sqlite:///", "", 1))
        if str(db_path) != ":memory:":
            db_path.parent.mkdir(parents=True, exist_ok=True)

    if database_uri.startswith("sqlite"):
        _engine = create_engine(
            database_uri,
            connect_args={"check_same_thread": False},
            future=True,
        )
    else:
        engine_kwargs = {"pool_pre_ping": True, "future": True}
        if os.getenv("VERCEL"):
            engine_kwargs["poolclass"] = NullPool
        _engine = create_engine(database_uri, **engine_kwargs)
    db_session.configure(bind=_engine)

    # Import các model để SQLAlchemy nhận diện metadata trước khi create_all
    from app.models.user import User  # noqa: F401
    from app.models.product import Product  # noqa: F401
    from app.models.price_history import PriceHistory  # noqa: F401
    from app.models.alert import Alert  # noqa: F401
    from app.models.notification import Notification  # noqa: F401

    Base.metadata.create_all(bind=_engine)
    _ensure_product_columns(_engine)
    _ensure_user_columns(_engine)
    return _engine


def _ensure_product_columns(engine) -> None:
    """Tự động bổ sung cột category, brand cho CSDL SQLite cũ nếu chưa có."""
    if engine.dialect.name != "sqlite":
        return
    from sqlalchemy import text

    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(products)")).fetchall()
        existing_cols = {row[1] for row in rows}
        if "category" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN category VARCHAR(100)"))
        if "brand" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN brand VARCHAR(100)"))
        if "sale_quantity" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN sale_quantity INTEGER"))
        if "sale_sold" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN sale_sold INTEGER"))
        if "sale_start_at" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN sale_start_at DATETIME"))
        if "sale_end_at" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN sale_end_at DATETIME"))
        if "original_price" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN original_price FLOAT"))
        if "sold_count" not in existing_cols:
            conn.execute(text("ALTER TABLE products ADD COLUMN sold_count INTEGER"))


def _ensure_user_columns(engine) -> None:
    """Tự động bổ sung cột xác minh Gmail cho bảng users cũ (tài khoản cũ giữ is_verified=1)."""
    if engine.dialect.name != "sqlite":
        return
    from sqlalchemy import text

    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).fetchall()
        existing_cols = {row[1] for row in rows}
        if "is_verified" not in existing_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_verified BOOLEAN NOT NULL DEFAULT 1"))
        if "verification_code" not in existing_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN verification_code VARCHAR(16)"))
        if "verification_expires_at" not in existing_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN verification_expires_at DATETIME"))


def get_engine():
    return _engine
