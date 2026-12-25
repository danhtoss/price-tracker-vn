from datetime import datetime, timezone
import pytest

from app.config import TestConfig
from app.models import db_session, init_db
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.services.alert_service import create_or_update_alert, evaluate_alerts_for_product
from app.services.auth_service import authenticate_user, register_user
from app.services.product_service import simulate_sale_drop


@pytest.fixture
def db():
    init_db(TestConfig.SQLALCHEMY_DATABASE_URI)
    yield db_session
    db_session.remove()


def test_user_password_hashing_and_auth(db):
    user, err = register_user("tester@gmail.com", "secret123")
    assert err is None
    assert user is not None
    assert user.password_hash != "secret123"
    assert authenticate_user("tester@gmail.com", "secret123") is not None
    assert authenticate_user("tester@gmail.com", "wrong") is None


def test_product_stats_and_no_duplicate_alerts(db):
    user, _ = register_user("buyer@gmail.com", "123456")
    product = Product(
        url="https://tiki.vn/test-p111.html",
        name="Sản phẩm kiểm thử",
        platform="Tiki",
        current_price=10000000.0,
    )
    db.add(product)
    db.flush()

    now = datetime.now(timezone.utc)
    db.add(PriceHistory(product_id=product.id, price=12000000.0, recorded_at=now))
    db.add(PriceHistory(product_id=product.id, price=10000000.0, recorded_at=now))
    db.commit()

    stats = product.get_price_stats()
    assert stats["min_price"] == 10000000.0
    assert stats["max_price"] == 12000000.0
    assert stats["avg_price"] == 11000000.0
    assert stats["trend"] == "down"

    alert, err = create_or_update_alert(user.id, product.id, target_price=9000000.0)
    assert err is None
    assert alert.effective_target_price() == 9000000.0

    dry_run_mail = {"MAIL_USERNAME": "", "MAIL_PASSWORD": ""}

    # Chưa chạm ngưỡng -> không gửi
    assert evaluate_alerts_for_product(product, mail_config=dry_run_mail) == []

    # Kích hoạt Flash Sale giảm còn 8.000.000₫ -> gửi lần 1
    _, triggered, err = simulate_sale_drop(
        product.id, new_price=8000000.0, mail_config=dry_run_mail
    )
    assert err is None
    assert len(triggered) == 1
    assert triggered[0]["sent"] is True

    # Chạy lại ở cùng mức giá 8.000.000₫ -> chống gửi lặp
    assert evaluate_alerts_for_product(product, mail_config=dry_run_mail) == []

    # Giảm sâu hơn nữa xuống 7.500.000₫ -> gửi lại cảnh báo mới
    _, triggered_again, _ = simulate_sale_drop(
        product.id, new_price=7500000.0, mail_config=dry_run_mail
    )
    assert len(triggered_again) == 1
