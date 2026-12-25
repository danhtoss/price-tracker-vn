import pytest

from app import create_app
from app.config import TestConfig
from app.models import db_session
from app.models.product import Product
from app.models.user import User


@pytest.fixture
def client():
    app = create_app(config_class=TestConfig, start_background_scheduler=False)
    with app.test_client() as client:
        yield client
    db_session.remove()


def test_home_and_auth_flow(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "PriceTracker VN" in resp.get_data(as_text=True)

    # Từ chối email không phải @gmail.com
    bad_resp = client.post(
        "/register",
        data={
            "email": "user@yahoo.com",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=True,
    )
    assert bad_resp.status_code == 200
    assert "@gmail.com" in bad_resp.get_data(as_text=True)
    assert db_session.query(User).filter_by(email="user@yahoo.com").first() is None

    # Đăng ký bằng @gmail.com -> chuyển tới /verify-email, chưa đăng nhập
    resp = client.post(
        "/register",
        data={
            "email": "webuser@gmail.com",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/verify-email" in resp.headers["Location"]

    user = db_session.query(User).filter_by(email="webuser@gmail.com").first()
    assert user is not None
    assert user.is_verified is False
    assert user.verification_code and len(user.verification_code) == 6
    initial_otp = user.verification_code

    # Đăng nhập khi chưa xác minh -> bị chặn và chuyển tới /verify-email
    login_unverified = client.post(
        "/login",
        data={"email": "webuser@gmail.com", "password": "password123"},
        follow_redirects=False,
    )
    assert login_unverified.status_code == 302
    assert "/verify-email" in login_unverified.headers["Location"]

    # Gửi lại mã OTP -> sinh mã mới
    resend_resp = client.post(
        "/verify-email/resend",
        data={"email": "webuser@gmail.com"},
        follow_redirects=True,
    )
    assert resend_resp.status_code == 200
    user = db_session.query(User).filter_by(email="webuser@gmail.com").first()
    new_otp = user.verification_code
    assert new_otp and len(new_otp) == 6

    # Nhập sai mã OTP -> báo lỗi, chưa kích hoạt
    wrong_otp = "000000" if new_otp != "000000" else "999999"
    bad_verify = client.post(
        "/verify-email",
        data={"email": "webuser@gmail.com", "code": wrong_otp},
        follow_redirects=True,
    )
    assert "không chính xác" in bad_verify.get_data(as_text=True)
    user = db_session.query(User).filter_by(email="webuser@gmail.com").first()
    assert user.is_verified is False

    # Nhập đúng mã OTP mới -> kích hoạt và tự động đăng nhập
    ok_verify = client.post(
        "/verify-email",
        data={"email": "webuser@gmail.com", "code": new_otp},
        follow_redirects=True,
    )
    assert ok_verify.status_code == 200
    assert "webuser@gmail.com" in ok_verify.get_data(as_text=True)
    user = db_session.query(User).filter_by(email="webuser@gmail.com").first()
    assert user.is_verified is True
    assert user.verification_code is None
    assert initial_otp is not None

    # Đăng xuất và đăng nhập lại bình thường sau khi đã xác minh
    client.get("/logout")
    relogin = client.post(
        "/login",
        data={"email": "webuser@gmail.com", "password": "password123"},
        follow_redirects=True,
    )
    assert relogin.status_code == 200
    assert "Chào mừng webuser@gmail.com" in relogin.get_data(as_text=True)

    # Tạo sản phẩm trong DB và kiểm tra trang chi tiết + API lịch sử giá
    product = Product(
        url="https://tiki.vn/demo-p999.html",
        name="Laptop Demo Test",
        platform="Tiki",
        current_price=15000000.0,
    )
    db_session.add(product)
    db_session.commit()

    detail_resp = client.get(f"/products/{product.id}")
    assert detail_resp.status_code == 200
    assert "Laptop Demo Test" in detail_resp.get_data(as_text=True)

    api_resp = client.get(f"/api/products/{product.id}/history")
    assert api_resp.status_code == 200
    assert api_resp.get_json()["current_price"] == 15000000.0


def test_alert_requires_login_and_shows_watched_products(client):
    from app.models.alert import Alert

    product = Product(
        url="https://tiki.vn/watch-item-p777.html",
        name="Tai nghe Sony Test Quan Tâm",
        platform="Tiki",
        current_price=5000000.0,
    )
    db_session.add(product)
    db_session.commit()
    product_id = product.id

    # Chưa đăng nhập -> bị chuyển hướng tới /login, không tạo alert hay user rác
    anon_resp = client.post(
        f"/products/{product_id}/alert",
        data={"notify_email": "hacker@gmail.com", "target_price": "4000000"},
        follow_redirects=False,
    )
    assert anon_resp.status_code == 302
    assert "/login" in anon_resp.headers["Location"]
    assert db_session.query(Alert).count() == 0
    assert db_session.query(User).filter_by(email="hacker@gmail.com").first() is None

    # Tạo tài khoản đã xác minh và đăng nhập
    user = User(email="owner@gmail.com", is_verified=True)
    user.set_password("123456")
    db_session.add(user)
    db_session.commit()
    owner_id = user.id

    login_resp = client.post(
        "/login",
        data={"email": "owner@gmail.com", "password": "123456"},
        follow_redirects=True,
    )
    assert login_resp.status_code == 200

    # Dù cố gửi kèm notify_email khác, cảnh báo vẫn chỉ gắn cho owner@gmail.com
    set_resp = client.post(
        f"/products/{product_id}/alert",
        data={"notify_email": "other@gmail.com", "target_price": "4500000"},
        follow_redirects=True,
    )
    assert set_resp.status_code == 200
    assert "owner@gmail.com" in set_resp.get_data(as_text=True)
    assert db_session.query(User).filter_by(email="other@gmail.com").first() is None

    alert = db_session.query(Alert).filter_by(product_id=product_id).first()
    assert alert is not None
    assert alert.user_id == owner_id
    alert_id = alert.id

    # Trang chủ và /alerts đều hiển thị Sản phẩm quan tâm
    home_html = client.get("/").get_data(as_text=True)
    assert "Sản phẩm quan tâm (1)" in home_html
    assert "Tai nghe Sony Test Quan Tâm" in home_html

    alerts_html = client.get("/alerts").get_data(as_text=True)
    assert "owner@gmail.com" in alerts_html
    assert "Tai nghe Sony Test Quan Tâm" in alerts_html

    # Xóa sản phẩm quan tâm thành công
    del_resp = client.post(f"/alerts/{alert_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db_session.query(Alert).count() == 0


def test_user_notification_bell_flow(client):
    from app.services.alert_service import create_or_update_alert
    from app.services.product_service import simulate_sale_drop

    user_a = User(email="alice@gmail.com", is_verified=True)
    user_a.set_password("123456")
    user_b = User(email="bob@gmail.com", is_verified=True)
    user_b.set_password("123456")
    product = Product(
        url="https://tiki.vn/notif-bell-p888.html",
        name="iPhone Bell Test",
        platform="Tiki",
        current_price=20000000.0,
    )
    db_session.add_all([user_a, user_b, product])
    db_session.commit()

    create_or_update_alert(user_a.id, product.id, target_price=18000000.0)
    dry_mail = {"MAIL_USERNAME": "", "MAIL_PASSWORD": ""}
    simulate_sale_drop(product.id, new_price=17000000.0, mail_config=dry_mail)

    # User A thấy 1 thông báo chưa đọc và badge trên navbar
    client.post("/login", data={"email": "alice@gmail.com", "password": "123456"})
    home_html = client.get("/").get_data(as_text=True)
    assert "notifBellBtn" in home_html
    assert "iPhone Bell Test" in home_html

    notif_data = client.get("/api/notifications").get_json()
    assert notif_data["unread_count"] == 1
    assert len(notif_data["items"]) == 1
    notif_id = notif_data["items"][0]["id"]

    # Tách biệt tài khoản: User B không thấy thông báo của User A
    client.get("/logout")
    client.post("/login", data={"email": "bob@gmail.com", "password": "123456"})
    bob_data = client.get("/api/notifications").get_json()
    assert bob_data["unread_count"] == 0
    assert bob_data["items"] == []

    # Quay lại User A: đánh dấu đã đọc 1 mục, đánh dấu tất cả, xóa hết
    client.get("/logout")
    client.post("/login", data={"email": "alice@gmail.com", "password": "123456"})
    r_one = client.post(f"/api/notifications/{notif_id}/read").get_json()
    assert r_one["ok"] is True and r_one["unread_count"] == 0

    r_all = client.post("/api/notifications/read-all").get_json()
    assert r_all["ok"] is True and r_all["unread_count"] == 0

    r_clear = client.post("/api/notifications/clear").get_json()
    assert r_clear["ok"] is True and r_clear["unread_count"] == 0
    assert client.get("/api/notifications").get_json()["items"] == []
