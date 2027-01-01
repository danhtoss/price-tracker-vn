import pytest

from app import create_app
from app.config import TestConfig
from app.crawlers import MockStoreCrawler, get_crawler_for_url
from app.models import db_session
from app.models.product import Product
from app.services.recommendation_service import recommend_for_product
from mock_store.app import app as mock_app
from mock_store.catalog import MockCatalog


@pytest.fixture
def client():
    app = create_app(config_class=TestConfig, start_background_scheduler=False)
    with app.test_client() as c:
        yield c
    db_session.remove()


def test_onboarding_modal_and_multi_filter_pagination(client):
    # Tạo 26 sản phẩm để kiểm tra phân trang 24 SP/trang
    for i in range(1, 27):
        db_session.add(
            Product(
                url=f"http://127.0.0.1:5001/product/{i}",
                name=f"Apple iPhone Model {i}",
                platform="TechZone" if i % 2 == 0 else "MegaMart",
                category="Điện thoại",
                brand="Apple",
                current_price=20000000.0 + i * 100000,
            )
        )
    db_session.commit()

    # Lần đầu vào / vẫn trả 200 OK (không redirect) và có Modal sở thích
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "preferencesModal" in html
    assert "Trang 1/2" in html

    # Lưu sở thích qua POST /preferences
    pref_resp = client.post(
        "/preferences",
        data={"categories": ["Điện thoại"], "platforms": ["TechZone"], "keyword": "iPhone"},
        follow_redirects=True,
    )
    assert pref_resp.status_code == 200
    assert "13 sản phẩm" in pref_resp.get_data(as_text=True)

    # Lọc nhiều cửa hàng qua getlist("platform")
    multi_resp = client.get("/?platform=TechZone&platform=MegaMart&category=Điện thoại")
    assert multi_resp.status_code == 200
    assert "26 sản phẩm" in multi_resp.get_data(as_text=True)

    # Thêm 1 sản phẩm thật để kiểm tra ưu tiên sản phẩm thật lên trước khi tìm kiếm
    db_session.add(
        Product(
            url="https://tiki.vn/apple-iphone-real-p123.html",
            name="Apple iPhone 17 Pro Max",
            platform="Tiki",
            category="Điện thoại",
            brand="Apple",
            current_price=30000000.0,
        )
    )
    db_session.commit()

    # Tìm kiếm không dấu ("dien thoai") ưu tiên chỉ trả về sản phẩm thật và bảng so sánh giá sàn thật
    no_accent_resp = client.get("/?q=dien thoai")
    assert no_accent_resp.status_code == 200
    no_accent_html = no_accent_resp.get_data(as_text=True)
    assert "1 sản phẩm" in no_accent_html
    assert "Sàn thật" in no_accent_html
    assert "Sàn ảo (:5001)" in no_accent_html
    assert "So sánh giá trên mọi nền tảng" in no_accent_html
    assert "Sản phẩm thật trên các sàn" in no_accent_html

    # Bỏ qua modal
    skip_resp = client.post("/preferences/skip", follow_redirects=True)
    assert skip_resp.status_code == 200

    # Tắt hiển thị sản phẩm ảo MockStore -> khi xem tất cả (?reset=1) chỉ còn 1 sản phẩm thật
    toggle_off = client.post("/mock-sync/toggle", follow_redirects=True)
    assert toggle_off.status_code == 200
    assert "Đang ẩn SP ảo (:5001)" in toggle_off.get_data(as_text=True)
    real_only = client.get("/?reset=1")
    assert "1 sản phẩm" in real_only.get_data(as_text=True)

    # Bật lại hiển thị sản phẩm ảo MockStore
    toggle_on = client.post("/mock-sync/toggle", follow_redirects=True)
    assert toggle_on.status_code == 200
    assert "Đang hiện SP ảo (:5001)" in toggle_on.get_data(as_text=True)


def test_recommendation_scoring(client):
    target = Product(
        url="http://127.0.0.1:5001/product/100",
        name="Apple iPhone 16 Pro 256GB",
        platform="TechZone",
        category="Điện thoại",
        brand="Apple",
        current_price=25000000.0,
    )
    cheaper_other = Product(
        url="http://127.0.0.1:5001/product/101",
        name="Apple iPhone 16 Pro 256GB",
        platform="MegaMart",
        category="Điện thoại",
        brand="Apple",
        current_price=23500000.0,
    )
    unrelated = Product(
        url="http://127.0.0.1:5001/product/102",
        name="Garmin Watch Active",
        platform="VNShop",
        category="Đồng hồ thông minh",
        brand="Garmin",
        current_price=5000000.0,
    )
    db_session.add_all([target, cheaper_other, unrelated])
    db_session.commit()

    recs = recommend_for_product(target, limit=4)
    assert len(recs) == 1
    assert recs[0]["product"].id == cheaper_other.id
    assert recs[0]["savings"] == 1500000.0
    assert any("Rẻ hơn ở MegaMart" in r for r in recs[0]["reasons"])


def _login_mock_admin(mc, username: str = "admin", password: str = "danh@2026"):
    return mc.post(
        "/admin/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def test_mock_store_catalog_and_crawler():
    cat = MockCatalog()
    assert len(cat.products) == 1000

    p = cat.apply_discount(1, discount_percent=20)
    assert p is not None and p.is_discounted is True
    assert p.current_price < p.original_price

    changes = cat.get_changes()
    assert any(item.id == 1 for item in changes)

    restored = cat.restore_price(1)
    assert restored is not None and restored.is_discounted is False

    # MockStoreCrawler chỉ bắt port 5001
    assert isinstance(get_crawler_for_url("http://127.0.0.1:5001/product/1"), MockStoreCrawler)
    assert not MockStoreCrawler.can_handle("http://127.0.0.1:5000/products/1")

    with mock_app.test_client() as mc:
        assert mc.get("/").status_code == 200
        assert mc.get("/admin").status_code == 302
        _login_mock_admin(mc)
        assert mc.get("/admin").status_code == 200
        assert mc.get("/svg/1.svg").status_code == 200
        assert mc.get("/api/products/1").get_json()["id"] == 1
        assert mc.get("/api/products/changes").status_code == 200


def test_live_search_and_save_persists_real_products(client, monkeypatch):
    from app.crawlers.base import ProductData
    from app.services import live_search_service

    live_search_service._RECENT_LIVE_QUERIES.clear()
    monkeypatch.setattr(
        live_search_service,
        "_search_tiki",
        lambda q, limit=3: [
            ProductData(
                name="iPhone 16 128GB",
                price=21990000.0,
                image_url="https://salt.tikicdn.com/test.jpg",
                platform="Tiki",
                url="https://tiki.vn/iphone-16-p999.html",
            )
        ],
    )
    monkeypatch.setattr(live_search_service, "_search_cellphones", lambda q, limit=3: [])
    monkeypatch.setattr(
        live_search_service,
        "_search_fptshop",
        lambda q, limit=3: [
            ProductData(
                name="iPhone 16 128GB",
                price=24990000.0,
                image_url="https://cdn2.fptshop.com.vn/test.png",
                platform="FPT Shop",
                url="https://fptshop.com.vn/dien-thoai/iphone-16",
            )
        ],
    )
    monkeypatch.setattr(live_search_service, "_search_tgdd", lambda q, limit=3: [])

    saved = live_search_service.live_search_and_save("iphone 16")
    assert saved == 2
    assert db_session.query(Product).count() == 2
    # Gọi lại trong TTL 5 phút -> dùng cache, không quét lại
    assert live_search_service.live_search_and_save("iphone 16") == 0


def test_review_fixes_timeout_multicat_garmin_and_mock_discount(client, monkeypatch):
    from app.services import live_search_service
    from app.services.recommendation_service import infer_category_and_brand

    # 1. Garmin được nhận diện brand
    assert infer_category_and_brand("Garmin Forerunner 265") == ("Đồng hồ thông minh", "Garmin")

    # 2. Đa danh mục ở Modal giữ nguyên khi chuyển sang trang 2 và tự bật show_mock khi chọn TechZone
    for i in range(1, 27):
        db_session.add(
            Product(
                url=f"http://127.0.0.1:5001/product/{500 + i}",
                name=f"MultiCat Item {i}",
                platform="TechZone",
                category="Điện thoại" if i <= 25 else "Laptop",
                brand="Apple",
                current_price=10000000.0,
            )
        )
    db_session.commit()

    client.post("/mock-sync/toggle")  # tắt show_mock -> False
    pref = client.post(
        "/preferences",
        data={"categories": ["Điện thoại", "Laptop"], "platforms": ["TechZone"]},
        follow_redirects=True,
    )
    assert "Đang hiện SP ảo (:5001)" in pref.get_data(as_text=True)
    page2 = client.get("/?page=2")
    assert page2.status_code == 200
    assert "26 sản phẩm" in page2.get_data(as_text=True)

    # 3. TimeoutError trong as_completed không gây crash 500
    live_search_service._RECENT_LIVE_QUERIES.clear()

    def raise_timeout(*args, **kwargs):
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr(live_search_service, "as_completed", raise_timeout)
    saved, report = live_search_service.live_search_with_report("macbook")
    assert saved == 0
    assert report["total_found"] == 0

    # 4. Nhập chữ vào /admin/discount trên MockStore không bị lỗi 500
    with mock_app.test_client() as mc:
        _login_mock_admin(mc)
        resp = mc.post("/admin/discount/1", data={"discount_percent": "abc"}, follow_redirects=False)
        assert resp.status_code == 302


def test_recommendations_respect_brand_and_price_range(client):
    from app.services.recommendation_service import recommend_for_preferences

    searched_apple = Product(
        url="http://127.0.0.1:5001/product/901",
        name="Apple Pro Max 128GB (Điện thoại)",
        platform="VNShop",
        category="Điện thoại",
        brand="Apple",
        current_price=18700000.0,
    )
    apple_in_range_real = Product(
        url="https://fptshop.com.vn/dien-thoai/iphone-14-pro-max",
        name="iPhone 14 Pro Max",
        platform="FPT Shop",
        category="Điện thoại",
        brand="Apple",
        current_price=15990000.0,
    )
    apple_in_range_mock = Product(
        url="http://127.0.0.1:5001/product/902",
        name="Apple Pro Max 128GB (Điện thoại)",
        platform="TechZone",
        category="Điện thoại",
        brand="Apple",
        current_price=17300000.0,
    )
    samsung_same_cat = Product(
        url="https://fptshop.com.vn/dien-thoai/samsung-galaxy-s24-ultra",
        name="Samsung Galaxy S24 Ultra 5G",
        platform="FPT Shop",
        category="Điện thoại",
        brand="Samsung",
        current_price=23450000.0,
    )
    apple_way_too_expensive = Product(
        url="https://tiki.vn/apple-iphone-17-pro-max-p999.html",
        name="Apple iPhone 17 Pro Max",
        platform="Tiki",
        category="Điện thoại",
        brand="Apple",
        current_price=33150000.0,
    )
    db_session.add_all(
        [
            searched_apple,
            apple_in_range_real,
            apple_in_range_mock,
            samsung_same_cat,
            apple_way_too_expensive,
        ]
    )
    db_session.commit()

    # Tìm Apple 18.7tr -> ưu tiên Apple trong tầm giá, KHÔNG đẩy Samsung hay Apple 33tr lên đầu
    recs = recommend_for_preferences(
        categories=["Điện thoại"],
        keyword="Apple Pro Max 128GB",
        limit=2,
        include_mock=True,
        reference_price=18700000.0,
        exclude_ids={searched_apple.id},
    )
    rec_ids = [r.id for r in recs]
    assert rec_ids == [apple_in_range_real.id, apple_in_range_mock.id]

    # Tương tự cho recommend_for_product ở trang chi tiết (đúng hãng Apple, trong tầm giá, ưu tiên rẻ hơn ở cửa hàng khác)
    detail_recs = recommend_for_product(searched_apple, limit=2)
    assert [d["product"].id for d in detail_recs] == [apple_in_range_mock.id, apple_in_range_real.id]


def test_category_first_recs_synonyms_and_comparison_savings(client):
    from app.services.recommendation_service import (
        build_price_comparison,
        recommend_for_preferences,
    )
    from app.utils.text_utils import matches_vi_query

    # 1. Từ đồng nghĩa "may tinh xach tay" không được khớp iPad / máy tính bảng
    assert matches_vi_query("Máy tính bảng iPad A16 WiFi", "may tinh xach tay") is False
    assert matches_vi_query("Laptop Asus Vivobook 14", "may tinh xach tay") is True

    # 2. recommend_for_product trên Điện thoại phải ưu tiên Điện thoại hơn Đồng hồ/Tablet cùng hãng
    phone_target = Product(
        url="https://tiki.vn/iphone-17-pm-test.html",
        name="Apple iPhone 17 Pro Max",
        platform="Tiki",
        category="Điện thoại",
        brand="Apple",
        current_price=11796000.0,
    )
    apple_watch = Product(
        url="http://127.0.0.1:5001/product/951",
        name="Apple Watch Active 45mm (Đồng hồ thông minh)",
        platform="VNShop",
        category="Đồng hồ thông minh",
        brand="Apple",
        current_price=11800000.0,
    )
    apple_phone = Product(
        url="https://fptshop.com.vn/dien-thoai/iphone-16e-test",
        name="iPhone 16e",
        platform="FPT Shop",
        category="Điện thoại",
        brand="Apple",
        current_price=13690000.0,
    )
    apple_laptop = Product(
        url="https://fptshop.com.vn/may-tinh-xach-tay/macbook-test",
        name="Laptop MacBook Air",
        platform="FPT Shop",
        category="Laptop",
        brand="Apple",
        current_price=15000000.0,
    )
    db_session.add_all([phone_target, apple_watch, apple_phone, apple_laptop])
    db_session.commit()

    p_recs = recommend_for_product(phone_target, limit=1)
    assert p_recs[0]["product"].id == apple_phone.id

    # 3. recommend_for_preferences suy luận danh mục từ keyword không dấu "dien thoai"
    pref_recs = recommend_for_preferences(keyword="dien thoai", limit=1, include_mock=True)
    assert pref_recs[0].category == "Điện thoại"

    # 4. build_price_comparison tính savings dựa trên đúng 10 dòng hiển thị
    many = [
        Product(
            url=f"https://fptshop.com.vn/laptop/l{i}",
            name=f"Laptop Model {i}",
            platform="FPT Shop",
            category="Laptop",
            brand="Asus",
            current_price=10000000.0 + i * 1000000.0,
        )
        for i in range(15)
    ]
    groups = build_price_comparison(many)
    assert len(groups[0]["offers"]) == 10
    assert groups[0]["savings"] == groups[0]["offers"][-1].current_price - groups[0]["offers"][0].current_price

    # 5. toggle_mock_store giữ nguyên next URL nội bộ (chống mất /?reset=1 do no-referrer)
    tog = client.post("/mock-sync/toggle", data={"next": "/?reset=1"}, follow_redirects=False)
    assert tog.status_code == 302
    assert tog.headers["Location"].endswith("/?reset=1")

    # Open-redirect protection: bỏ qua URL ngoài
    tog_ext = client.post("/mock-sync/toggle", data={"next": "//evil.com"}, follow_redirects=False)
    assert tog_ext.status_code == 302
    assert tog_ext.headers["Location"].endswith("/")


def test_mock_store_sale_quantity_and_time_tracking(client, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.models.price_history import PriceHistory
    from app.services import mock_sync_service

    # 1. Tạo sale kèm số lượng=5 và thời lượng=15 phút
    cat = MockCatalog()
    p = cat.apply_discount(1, discount_percent=30, sale_quantity=5, duration_minutes=15)
    assert p is not None and p.is_discounted is True
    assert p.sale_quantity == 5
    assert p.sale_sold == 0
    assert p.sale_start_at is not None and p.sale_end_at is not None

    # 2. Ghi nhận lượt mua: giảm dần suất còn lại, bán hết (5/5) tự khôi phục giá gốc
    cat.record_sale_purchase(1, qty=2)
    assert cat.get(1).sale_sold == 2
    assert cat.get(1).is_discounted is True

    cat.record_sale_purchase(1, qty=3)
    sold_out_p = cat.get(1)
    assert sold_out_p.is_discounted is False
    assert sold_out_p.current_price == sold_out_p.original_price
    assert sold_out_p.sale_quantity is None

    # 3. Hết thời gian sale -> tự khôi phục giá gốc
    p_exp = cat.apply_discount(2, discount_percent=20, sale_quantity=10, duration_minutes=10)
    p_exp.sale_end_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    checked = cat.get(2)
    assert checked.is_discounted is False
    assert checked.current_price == checked.original_price
    assert checked.sale_end_at is None

    # 4. sync_mock_changes() đồng bộ SL + thời gian mà không ghi trùng PriceHistory khi chỉ đổi sale_sold
    mock_sync_service._last_sync_iso = None
    sale_item = cat.apply_discount(3, discount_percent=25, sale_quantity=8, duration_minutes=20)
    first_payload = {
        "server_time": datetime.now(timezone.utc).isoformat(),
        "items": [sale_item.to_dict()],
    }

    class _FakeResp:
        def __init__(self, data):
            self._data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self._data

    monkeypatch.setattr(mock_sync_service.requests, "get", lambda *a, **kw: _FakeResp(first_payload))
    res1 = mock_sync_service.sync_mock_changes()
    assert res1["reachable"] is True and res1["updated"] == 1
    assert res1["drops"][0]["sale_quantity"] == 8
    assert res1["drops"][0]["sale_remaining"] == 8

    prod = db_session.query(Product).filter_by(url=sale_item.url).first()
    assert prod is not None
    assert prod.sale_quantity == 8 and prod.sale_sold == 0
    hist_count_before = db_session.query(PriceHistory).filter_by(product_id=prod.id).count()

    # Chỉ tăng sale_sold (giá giữ nguyên)
    cat.record_sale_purchase(3, qty=2)
    second_payload = {
        "server_time": datetime.now(timezone.utc).isoformat(),
        "items": [cat.get(3).to_dict()],
    }
    monkeypatch.setattr(mock_sync_service.requests, "get", lambda *a, **kw: _FakeResp(second_payload))
    res2 = mock_sync_service.sync_mock_changes()
    assert res2["updated"] == 1 and res2["drops"] == []

    prod = db_session.query(Product).filter_by(url=sale_item.url).first()
    assert prod.sale_sold == 2
    assert db_session.query(PriceHistory).filter_by(product_id=prod.id).count() == hist_count_before

    # API /api/products/<id>/history trả về sale_info
    api_resp = client.get(f"/api/products/{prod.id}/history")
    assert api_resp.status_code == 200
    sale_info = api_resp.get_json()["sale_info"]
    assert sale_info["is_active"] is True
    assert sale_info["quantity"] == 8
    assert sale_info["sold"] == 2
    assert sale_info["remaining"] == 6


def test_mock_store_random_bulk_flash_sale():
    cat = MockCatalog()
    chosen = cat.apply_random_flash_sale(
        count=7, min_percent=15, max_percent=30, min_qty=5, max_qty=20, duration_minutes=25
    )
    assert len(chosen) == 7
    assert cat.count_discounted() == 7
    for p in chosen:
        assert p.is_discounted is True
        assert 5 <= p.sale_quantity <= 20
        assert p.sale_sold == 0
        assert p.sale_start_at is not None and p.sale_end_at is not None

    only_sale_items, only_sale_total = cat.list_products(only_discounted=True, per_page=50)
    assert only_sale_total == 7 and len(only_sale_items) == 7

    assert cat.restore_all_discounts() == 7
    assert cat.count_discounted() == 0

    # Test route /admin/random-sale, /admin?only_sale=1 và /admin/restore-all
    from mock_store.app import catalog as live_catalog

    live_catalog.restore_all_discounts()
    with mock_app.test_client() as mc:
        _login_mock_admin(mc)
        r = mc.post(
            "/admin/random-sale",
            data={"count": "5", "min_percent": "10", "max_percent": "25", "duration_minutes": "20"},
            follow_redirects=True,
        )
        assert r.status_code == 200
        assert "Đang Sale (5)" in r.get_data(as_text=True)

        restore_resp = mc.post("/admin/restore-all", follow_redirects=True)
        assert restore_resp.status_code == 200
        assert "Đang Sale (0)" in restore_resp.get_data(as_text=True)


def test_standalone_mock_store_and_remote_mock_url(client, monkeypatch):
    from app.services.recommendation_service import is_real_product
    from mock_store.app import app as mock_store_app

    # 1. MockStore standalone tự trả URL tuyệt đối theo domain đang chạy
    with mock_store_app.test_client() as mc:
        item = mc.get("/api/products/1").get_json()
        assert item["id"] == 1
        assert item["url"].startswith("http")
        assert "/product/1" in item["url"]
        assert "/svg/1.svg" in item["image_url"]

    # 2. MockStoreCrawler nhận diện URL từ biến môi trường MOCK_STORE_URL
    monkeypatch.setenv("MOCK_STORE_URL", "https://mock-store-vn.vercel.app")
    assert MockStoreCrawler.can_handle("https://mock-store-vn.vercel.app/product/42")
    assert not MockStoreCrawler.can_handle("https://tiki.vn/iphone-p123.html")

    # 3. is_real_product nhận diện đúng SP MockStore theo platform trên mọi domain
    remote_mock = Product(
        url="https://mock-store-vn.vercel.app/product/1",
        name="Apple Pro Max 128GB",
        platform="TechZone",
        current_price=17000000.0,
    )
    real_prod = Product(
        url="https://tiki.vn/iphone-16-p999.html",
        name="Apple iPhone 16",
        platform="Tiki",
        current_price=21000000.0,
    )
    assert is_real_product(remote_mock) is False
    assert is_real_product(real_prod) is True


def test_real_product_discount_and_sold_count_display(client, monkeypatch):
    from app.crawlers.base import BaseCrawler
    from app.services.mock_sync_service import DEFAULT_VERCEL_MOCK_STORE_URL, get_mock_store_url

    # 1. Mặc định khi VERCEL=1 không set MOCK_STORE_URL vẫn tự trỏ về https://mock-store-vn.vercel.app
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("MOCK_STORE_URL", raising=False)
    assert get_mock_store_url() == DEFAULT_VERCEL_MOCK_STORE_URL

    # 2. parse_sold_count xử lý tốt số nguyên và chuỗi tiếng Việt
    assert BaseCrawler.parse_sold_count("Đã bán 8,1k") == 8100
    assert BaseCrawler.parse_sold_count("1.2k") == 1200
    assert BaseCrawler.parse_sold_count("520") == 520
    assert BaseCrawler.parse_sold_count("1,5tr") == 1500000
    assert BaseCrawler.parse_sold_count(6450) == 6450

    # 3. Product.get_discount_info() & giao diện trang chi tiết + trang chủ
    p = Product(
        url="https://tiki.vn/macbook-discount-test.html",
        name="MacBook Pro Discount Test",
        platform="Tiki",
        category="Laptop",
        brand="Apple",
        current_price=30000000.0,
        original_price=36000000.0,
        sold_count=6450,
    )
    db_session.add(p)
    db_session.commit()
    info = p.get_discount_info()
    assert info["is_on_sale"] is True
    assert info["discount_percent"] == 17
    assert info["discount_amount"] == 6000000.0
    assert info["sold_count"] == 6450

    detail_html = client.get(f"/products/{p.id}").get_data(as_text=True)
    assert "-17%" in detail_html
    assert "Tiết kiệm 6.000.000₫" in detail_html
    assert "6.450 sản phẩm" in detail_html

    home_html = client.get("/?reset=1").get_data(as_text=True)
    assert "-17%" in home_html
    assert "Đã bán 6.450" in home_html


def test_live_search_filters_accessories_and_uses_category(monkeypatch):
    from app.services import live_search_service
    from app.services.recommendation_service import infer_category_and_brand, is_accessory_name

    # 1. Phụ kiện có chứa từ "laptop" bị gán là "Phụ kiện" chứ không phải "Laptop"
    junk_name = "Kẹp giữ cố định dây cáp sạc điện thoại, laptop gọn gàng chống rối"
    assert is_accessory_name(junk_name) is True
    assert infer_category_and_brand(junk_name)[0] == "Phụ kiện"

    # 2. _search_tiki dùng đúng category=8095 (không sort=price,asc) và lọc bỏ phụ kiện / giá rẻ
    captured_params = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {"name": junk_name, "price": 19000, "url_path": "kep-cap-p1.html"},
                    {"name": "Đèn led USB mini cho laptop", "price": 25000, "url_path": "den-led-p2.html"},
                    {"name": "Laptop Asus VivoBook 14", "price": 11990000, "url_path": "laptop-asus-p3.html"},
                ]
            }

    def fake_get(url, params=None, headers=None, timeout=6):
        captured_params.update(params or {})
        return _FakeResp()

    monkeypatch.setattr(live_search_service.requests, "get", fake_get)
    items = live_search_service._search_tiki("laptop", limit=5, category="Laptop")
    assert captured_params.get("category") == 8095
    assert "sort" not in captured_params
    assert [it.name for it in items] == ["Laptop Asus VivoBook 14"]


def test_shared_state_multi_worker_pg_skip_and_batch_sync(client, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.models import _ensure_product_columns, _ensure_user_columns
    from app.models.price_history import PriceHistory
    from app.services import mock_sync_service

    # 1. Hai worker MockCatalog dùng chung state_file: không mất cập nhật & lan truyền khôi phục giá
    shared_file = tmp_path / "sales.json"
    cat_a = MockCatalog(state_file=shared_file)
    cat_b = MockCatalog(state_file=shared_file)

    cat_a.apply_discount(1, discount_percent=30, sale_quantity=10, duration_minutes=15)
    cat_b.apply_discount(2, discount_percent=20, sale_quantity=5, duration_minutes=15)
    cat_b.record_sale_purchase(1, qty=1)
    assert cat_a.get(1).sale_sold == 1
    assert cat_a.get(2).is_discounted is True

    cat_b.restore_price(1)
    restored_a = cat_a.get(1)
    assert restored_a.is_discounted is False
    assert restored_a.current_price == restored_a.original_price
    assert cat_a.get(2).is_discounted is True
    changed_ids = {p.id for p in cat_a.get_changes()}
    assert {1, 2}.issubset(changed_ids)

    # 2. Helper migrate SQLite tự bỏ qua khi dialect là postgresql (không chạy PRAGMA)
    class _FakePgEngine:
        dialect = SimpleNamespace(name="postgresql")

        def begin(self):
            raise AssertionError("Không được chạy SQLite PRAGMA trên PostgreSQL")

    _ensure_product_columns(_FakePgEngine())
    _ensure_user_columns(_FakePgEngine())

    # 3. sync_initial_catalog chèn batch Product kèm PriceHistory
    class _FakeMockResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "items": [
                    {
                        "url": "https://mock-store-vn.vercel.app/product/1",
                        "name": "Apple Pro Max 128GB",
                        "platform": "TechZone",
                        "category": "Điện thoại",
                        "brand": "Apple",
                        "current_price": 17000000,
                        "original_price": 18000000,
                    },
                    {
                        "url": "https://mock-store-vn.vercel.app/product/2",
                        "name": "Samsung Ultra 256GB",
                        "platform": "MegaMart",
                        "category": "Điện thoại",
                        "brand": "Samsung",
                        "current_price": 20000000,
                        "original_price": 20000000,
                    },
                ]
            }

    monkeypatch.setattr(mock_sync_service.requests, "get", lambda *a, **kw: _FakeMockResp())
    added, err = mock_sync_service.sync_initial_catalog(base_url="https://mock-store-vn.vercel.app")
    assert err is None and added == 2
    assert db_session.query(Product).count() == 2
    assert db_session.query(PriceHistory).count() == 2


def test_mock_store_multi_day_sale_duration():
    from datetime import datetime
    from mock_store.app import catalog as mock_catalog

    def _duration_minutes(pid: int) -> float:
        p = mock_catalog.get(pid)
        assert p is not None and p.is_discounted is True
        start = datetime.fromisoformat(p.sale_start_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(p.sale_end_at.replace("Z", "+00:00"))
        return (end - start).total_seconds() / 60.0

    mock_catalog.restore_all_discounts()
    try:
        with mock_app.test_client() as mc:
            _login_mock_admin(mc)
            # 1. Sale 3 ngày cho SP #1
            r1 = mc.post(
                "/admin/discount/1",
                data={"discount_percent": "20", "sale_quantity": "10", "duration_value": "3", "duration_unit": "days"},
                follow_redirects=False,
            )
            assert r1.status_code == 302
            assert 4319 <= _duration_minutes(1) <= 4321

            # 2. Sale 5 giờ cho SP #2
            r2 = mc.post(
                "/admin/discount/2",
                data={"discount_percent": "15", "sale_quantity": "5", "duration_value": "5", "duration_unit": "hours"},
                follow_redirects=False,
            )
            assert r2.status_code == 302
            assert 299 <= _duration_minutes(2) <= 301

            # 3. Tương thích ngược duration_minutes cũ (45 phút) cho SP #3
            r3 = mc.post(
                "/admin/discount/3",
                data={"discount_percent": "10", "sale_quantity": "5", "duration_minutes": "45"},
                follow_redirects=False,
            )
            assert r3.status_code == 302
            assert 44 <= _duration_minutes(3) <= 46

            # 4. Nhập sai duration_value="abc" không bị 500
            r_bad = mc.post(
                "/admin/discount/4",
                data={"discount_percent": "15", "duration_value": "abc", "duration_unit": "days"},
                follow_redirects=False,
            )
            assert r_bad.status_code == 302
            assert mock_catalog.get(4).is_discounted is False

            # 5. Random sale 2 ngày
            mock_catalog.restore_all_discounts()
            r_rand = mc.post(
                "/admin/random-sale",
                data={"count": "3", "min_percent": "10", "max_percent": "20", "duration_value": "2", "duration_unit": "days"},
                follow_redirects=False,
            )
            assert r_rand.status_code == 302
            discounted = [p for p in mock_catalog.products.values() if p.is_discounted]
            assert len(discounted) == 3
            assert all(2879 <= _duration_minutes(p.id) <= 2881 for p in discounted)

            # 6. Giao diện /admin chứa đơn vị Phút/Giờ/Ngày và formatter multi-day
            admin_html = mc.get("/admin").get_data(as_text=True)
            assert 'name="duration_unit"' in admin_html
            assert "ngày" in admin_html
    finally:
        mock_catalog.restore_all_discounts()


def test_multi_word_search_and_category_filter_show_comparisons(client):
    from app.utils.text_utils import matches_vi_query

    # 1. Khớp từ khóa nhiều từ đảo thứ tự & từ đồng nghĩa
    assert matches_vi_query("Sony WH-1000 (Tai nghe)", "tai nghe sony") is True
    assert matches_vi_query("Dell Air (Laptop)", "laptop dell") is True
    assert matches_vi_query("Apple iPhone 17 Pro Max", "dien thoai apple") is True
    assert matches_vi_query("Apple iPhone 17 Pro Max 256GB", "iphone 256gb") is True
    assert matches_vi_query("Máy tính bảng iPad A16 WiFi", "may tinh xach tay") is False

    # 2. Tạo 1 SP thật + nhiều SP cùng tên trên nhiều sàn ảo -> vẫn hiện bảng so sánh đa sàn
    db_session.add_all(
        [
            Product(
                url="https://tiki.vn/sony-wh-1000-real.html",
                name="Tai nghe Sony WH-1000XM5",
                platform="Tiki",
                category="Tai nghe",
                brand="Sony",
                current_price=6990000.0,
            ),
            Product(
                url="http://127.0.0.1:5001/product/701",
                name="Sony WH-1000 ANC (Tai nghe)",
                platform="TechZone",
                category="Tai nghe",
                brand="Sony",
                current_price=3200000.0,
            ),
            Product(
                url="http://127.0.0.1:5001/product/702",
                name="Sony WH-1000 ANC (Tai nghe)",
                platform="MegaMart",
                category="Tai nghe",
                brand="Sony",
                current_price=3550000.0,
            ),
            Product(
                url="http://127.0.0.1:5001/product/703",
                name="Apple Pro Max 128GB (Điện thoại)",
                platform="TechZone",
                category="Điện thoại",
                brand="Apple",
                current_price=17300000.0,
            ),
            Product(
                url="http://127.0.0.1:5001/product/704",
                name="Apple Pro Max 128GB (Điện thoại)",
                platform="DigiStore",
                category="Điện thoại",
                brand="Apple",
                current_price=18000000.0,
            ),
        ]
    )
    db_session.commit()

    # Tìm "tai nghe sony" -> có cả bảng sàn thật lẫn nhóm so sánh đa sàn (TechZone vs MegaMart)
    r_search = client.get("/?q=tai nghe sony")
    assert r_search.status_code == 200
    html_search = r_search.get_data(as_text=True)
    assert "So sánh giá trên mọi nền tảng" in html_search
    assert "Sản phẩm thật trên các sàn" in html_search
    assert "Sony WH-1000 ANC (Tai nghe)" in html_search
    assert "2 nhóm" in html_search

    # Lọc danh mục không nhập từ khóa -> vẫn hiện bảng so sánh giá
    r_cat = client.get("/?category=Điện thoại")
    assert r_cat.status_code == 200
    html_cat = r_cat.get_data(as_text=True)
    assert "So sánh giá trên mọi nền tảng — Điện thoại" in html_cat
    assert "Apple Pro Max 128GB (Điện thoại)" in html_cat


def test_fpt_tgdd_direct_search_charger_filter_and_no_empty_cache(monkeypatch):
    from app.services import live_search_service
    from app.services.recommendation_service import infer_category_and_brand, is_accessory_name

    # 1. Nhận diện laptop gaming & chặn sạc laptop dù không chọn danh mục
    assert infer_category_and_brand("asus tuf") == ("Laptop", "Asus")
    charger_name = "Sạc dành cho Laptop ASUS TUF Gaming FX705GM 120W"
    assert is_accessory_name(charger_name) is True
    assert live_search_service._is_valid_result(charger_name, 490000.0, "", query="asus tuf") is False
    assert live_search_service._is_valid_result(
        "Asus TUF Gaming A15 FA506NCQ", 27390000.0, "", query="asus tuf"
    ) is True

    # 2. _search_fptshop parse JSON search API
    class _FakeFptResp:
        status_code = 200

        def json(self):
            return {
                "items": [
                    {
                        "displayName": "Asus TUF Gaming 16 FX610JH",
                        "slug": "may-tinh-xach-tay/asus-tuf-gaming-16-fx610jh",
                        "currentPrice": 40586000,
                        "originalPrice": 48990000,
                        "image": {"src": "https://cdn2.fptshop.com.vn/tuf.png"},
                        "sold": {"totalQuantity": 29},
                    }
                ]
            }

    monkeypatch.setattr(live_search_service.requests, "post", lambda *a, **kw: _FakeFptResp())
    fpt_items = live_search_service._search_fptshop("asus tuf", limit=5)
    assert len(fpt_items) == 1
    assert fpt_items[0].price == 40586000.0
    assert fpt_items[0].original_price == 48990000.0
    assert fpt_items[0].sold_count == 29
    assert fpt_items[0].url == "https://fptshop.com.vn/may-tinh-xach-tay/asus-tuf-gaming-16-fx610jh"

    # 3. _search_tgdd parse trực tiếp thẻ sản phẩm từ HTML kết quả tìm kiếm
    tgdd_html = """
    <div>
      <a href="/laptop/asus-tuf-a15">
        <img alt="Asus TUF Gaming A15 FA506NCQ" src="https://cdn.tgdd.vn/tuf.jpg"/>
      </a>
      <div>
        <a href="/laptop/asus-tuf-a15" title="Asus TUF Gaming A15 FA506NCQ">Asus TUF Gaming A15 FA506NCQ</a>
        <a href="/laptop/asus-tuf-a15"><span>27.390.000đ</span></a>
        <a href="/laptop/asus-tuf-a15"><del>30.490.000đ</del><span>-10%</span></a>
        <a href="/laptop/asus-tuf-a15"><span>Đã bán 3k</span></a>
      </div>
    </div>
    """

    class _FakeTgddResp:
        status_code = 200
        text = tgdd_html

    monkeypatch.setattr(live_search_service.requests, "get", lambda *a, **kw: _FakeTgddResp())
    tgdd_items = live_search_service._search_tgdd("asus tuf", limit=5)
    assert len(tgdd_items) == 1
    assert tgdd_items[0].name == "Asus TUF Gaming A15 FA506NCQ"
    assert tgdd_items[0].price == 27390000.0
    assert tgdd_items[0].original_price == 30490000.0
    assert tgdd_items[0].sold_count == 3000

    # 4. Kết quả 0 SP KHÔNG được cache 5 phút
    live_search_service._RECENT_LIVE_QUERIES.clear()
    calls = {"n": 0}

    def empty_search(q, limit=5, category=""):
        calls["n"] += 1
        return []

    monkeypatch.setattr(live_search_service, "_search_tiki", empty_search)
    monkeypatch.setattr(live_search_service, "_search_cellphones", empty_search)
    monkeypatch.setattr(live_search_service, "_search_fptshop", empty_search)
    monkeypatch.setattr(live_search_service, "_search_tgdd", empty_search)
    _, rep1 = live_search_service.live_search_with_report("khongtontai123")
    _, rep2 = live_search_service.live_search_with_report("khongtontai123")
    assert rep1["from_cache"] is False
    assert rep2["from_cache"] is False
    assert calls["n"] == 8


def test_tv_search_blocks_remotes_and_filters_price_outliers(client, monkeypatch):
    from app.crawlers.base import ProductData
    from app.services import live_search_service
    from app.services.recommendation_service import is_accessory_name

    # 1. Điều khiển tivi / giá treo phải bị nhận diện là phụ kiện
    assert is_accessory_name("Điều khiển tivi Sony giọng nói RMF-TX520P") is True
    assert is_accessory_name("Giá treo tivi Sony 43-65 inch xoay góc") is True
    assert is_accessory_name("Google Tivi Sony 4K 55 inch K-55S30") is False

    # 2. _filter_price_outliers loại bỏ hàng rẻ (< 20% trung vị) trước khi sort theo giá
    mixed = [
        ProductData(name="Tivi Sony A", price=12_000_000, image_url=None, platform="Tiki", url="https://tiki.vn/a"),
        ProductData(name="Tivi Sony B", price=15_000_000, image_url=None, platform="Tiki", url="https://tiki.vn/b"),
        ProductData(name="Tivi Sony C", price=18_000_000, image_url=None, platform="Tiki", url="https://tiki.vn/c"),
        ProductData(name="Tivi Sony D", price=22_000_000, image_url=None, platform="Tiki", url="https://tiki.vn/d"),
        ProductData(name="Nắp lưng Sony", price=120_000, image_url=None, platform="Tiki", url="https://tiki.vn/e"),
    ]
    kept = live_search_service._filter_price_outliers(mixed)
    assert [x.name for x in kept] == ["Tivi Sony A", "Tivi Sony B", "Tivi Sony C", "Tivi Sony D"]

    # 3. _search_tiki("tivi sony") dùng category=5015 và loại bỏ điều khiển
    captured = {}

    class _FakeTikiTv:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {"name": "Điều khiển tivi Sony RMF-TX520P", "price": 150000, "url_path": "remote-p1.html"},
                    {"name": "Google Tivi Sony 4K 43 inch K-43S30", "price": 12151000, "url_path": "tv-43-p2.html"},
                    {"name": "Google Tivi Sony 4K 55 inch K-55S30", "price": 14366000, "url_path": "tv-55-p3.html"},
                ]
            }

    def fake_get(url, params=None, headers=None, timeout=6):
        captured.update(params or {})
        return _FakeTikiTv()

    monkeypatch.setattr(live_search_service.requests, "get", fake_get)
    tv_items = live_search_service._search_tiki("tivi sony", limit=5)
    assert captured.get("category") == 5015
    assert [it.name for it in tv_items] == [
        "Google Tivi Sony 4K 43 inch K-43S30",
        "Google Tivi Sony 4K 55 inch K-55S30",
    ]

    # 4. Route /?q=tivi+sony tự loại bỏ điều khiển đã lưu trong CSDL và hiện đúng tivi thật
    db_session.add_all(
        [
            Product(
                url="https://tiki.vn/dieu-khien-sony-old.html",
                name="Điều khiển tivi Sony RMF-TX520P",
                platform="Tiki",
                category="Phụ kiện",
                brand="Sony",
                current_price=150000.0,
            ),
            Product(
                url="https://tiki.vn/tivi-sony-k43s30.html",
                name="Google Tivi Sony 4K 43 inch K-43S30",
                platform="Tiki",
                category="Tivi",
                brand="Sony",
                current_price=12151000.0,
            ),
            Product(
                url="https://fptshop.com.vn/tivi/sony-google-tivi-k-s30",
                name="Sony Google Tivi K S30",
                platform="FPT Shop",
                category="Tivi",
                brand="Sony",
                current_price=17990000.0,
            ),
        ]
    )
    db_session.commit()

    resp = client.get("/?q=tivi+sony")
    html = resp.get_data(as_text=True)
    assert "Google Tivi Sony 4K 43 inch K-43S30" in html
    assert "Sony Google Tivi K S30" in html
    assert "Điều khiển tivi Sony RMF-TX520P" not in html
    assert "So sánh giá trên mọi nền tảng" in html


def test_strict_category_recs_tiki_brand_filter_and_multi_platform_comparison(client, monkeypatch):
    from app.services import live_search_service
    from app.services.recommendation_service import (
        build_price_comparison,
        recommend_for_preferences,
        recommend_for_product,
    )

    # 1. Tìm "tivi sony" KHÔNG được gợi ý tai nghe chống ồn Sony (khác danh mục)
    sony_tv = Product(
        url="https://tiki.vn/google-tivi-sony-32.html",
        name="Google Tivi Sony 2K 32 inch KD-32W830K",
        platform="Tiki",
        category="Tivi",
        brand="Sony",
        current_price=7054000.0,
    )
    sony_headphone = Product(
        url="https://cellphones.com.vn/sony-wh-1000xm5.html",
        name="Tai nghe chống ồn Sony WH-1000XM5",
        platform="CellphoneS",
        category="Tai nghe",
        brand="Sony",
        current_price=6990000.0,
    )
    db_session.add_all([sony_tv, sony_headphone])
    db_session.commit()

    assert recommend_for_preferences(keyword="tivi sony", limit=4, exclude_ids={sony_tv.id}) == []
    assert recommend_for_product(sony_tv, limit=4) == []

    # 2. _search_tiki("tivi sony") loại bỏ TV hãng khác (Hisense/Coocaa) TRƯỚC khi lấy top rẻ nhất
    class _FakeTikiMixedBrands:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {"name": "Smart Tivi Hisense 43 inch", "price": 6344000, "url_path": "hisense-p1.html"},
                    {"name": "Google Tivi Coocaa 55 inch", "price": 7108000, "url_path": "coocaa-p2.html"},
                    {"name": "Google Tivi Sony 4K 43 inch K-43S30", "price": 12151000, "url_path": "sony-43-p3.html"},
                    {"name": "Google Tivi Sony 4K 55 inch K-55S30", "price": 14366000, "url_path": "sony-55-p4.html"},
                ]
            }

    monkeypatch.setattr(live_search_service.requests, "get", lambda *a, **kw: _FakeTikiMixedBrands())
    sony_items = live_search_service._search_tiki("tivi sony", limit=2)
    assert [x.name for x in sony_items] == [
        "Google Tivi Sony 4K 43 inch K-43S30",
        "Google Tivi Sony 4K 55 inch K-55S30",
    ]

    # 3. build_price_comparison đảm bảo hiện ít nhất 1 SP rẻ nhất từ MỖI nền tảng thật trong top 10
    many_tiki = [
        Product(
            url=f"https://tiki.vn/tv-sony-{i}.html",
            name=f"Tivi Sony Tiki Model {i}",
            platform="Tiki",
            category="Tivi",
            brand="Sony",
            current_price=10_000_000.0 + i * 100_000.0,
        )
        for i in range(10)
    ]
    fpt_tv = Product(
        url="https://fptshop.com.vn/tivi/sony-k-s30",
        name="Sony Google Tivi K S30",
        platform="FPT Shop",
        category="Tivi",
        brand="Sony",
        current_price=20_990_000.0,
    )
    dmx_tv = Product(
        url="https://www.dienmayxanh.com/tivi/sony-k-55s25vm2",
        name="Google Tivi Sony 4K 55 inch K-55S25VM2",
        platform="Điện Máy Xanh",
        category="Tivi",
        brand="Sony",
        current_price=18_500_000.0,
    )
    groups = build_price_comparison(many_tiki + [fpt_tv, dmx_tv])
    assert len(groups[0]["offers"]) == 10
    assert {o.platform for o in groups[0]["offers"]} == {"Tiki", "FPT Shop", "Điện Máy Xanh"}


def test_airpods_filter_and_real_catalog_snapshot(client, monkeypatch):
    from app import _seed_real_catalog_snapshot
    from app.services import live_search_service
    from app.services.recommendation_service import is_accessory_name

    # 1. Chặn bao case / nút tai nghe AirPods và dùng đúng category=1811 trên Tiki
    assert is_accessory_name("Bao Case Cho Airpods 1/ Airpods 2 silicon") is True
    assert is_accessory_name("Nút Tai Nghe Thay Thế AirPods Pro") is True
    assert is_accessory_name("Tai nghe Bluetooth Apple AirPods 4") is False
    assert live_search_service._is_valid_result("Bao Case Cho Airpods 1", 99000.0, "Tai nghe", query="airpods") is False
    assert live_search_service._is_valid_result("Tai nghe Bluetooth Apple AirPods 4", 3690000.0, "Tai nghe", query="airpods") is True

    captured = {}

    class _FakeTikiAirpods:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {"name": "Bao Case Cho Airpods 1/2", "price": 99000, "url_path": "case-p1.html"},
                    {"name": "Nút Tai Nghe Thay Thế AirPods Pro", "price": 109000, "url_path": "tips-p2.html"},
                    {"name": "Tai nghe Bluetooth Apple AirPods 4", "price": 3690000, "url_path": "airpods-4-p3.html"},
                ]
            }

    def fake_get(url, params=None, headers=None, timeout=6):
        captured.update(params or {})
        return _FakeTikiAirpods()

    monkeypatch.setattr(live_search_service.requests, "get", fake_get)
    items = live_search_service._search_tiki("airpods", limit=5)
    assert captured.get("category") == 1811
    assert [it.name for it in items] == ["Tai nghe Bluetooth Apple AirPods 4"]

    # 2. Snapshot data/real_catalog_seed.json nạp idempotent và không chứa phụ kiện
    added1 = _seed_real_catalog_snapshot()
    added2 = _seed_real_catalog_snapshot()
    assert added1 >= 50
    assert added2 == 0
    all_seeded = db_session.query(Product).all()
    assert not any(is_accessory_name(p.name) for p in all_seeded)
    assert {p.platform for p in all_seeded} >= {"Tiki", "FPT Shop"}


def test_mock_store_admin_auth_blocks_guests():
    from mock_store.app import catalog as mock_catalog

    mock_catalog.restore_all_discounts()
    try:
        with mock_app.test_client() as mc:
            # Khách chưa đăng nhập bị chuyển về /admin/login và không thể kích hoạt/khôi phục sale
            r_get = mc.get("/admin", follow_redirects=False)
            assert r_get.status_code == 302 and "/admin/login" in r_get.headers["Location"]

            for path, payload in (
                ("/admin/discount/1", {"discount_percent": "30"}),
                ("/admin/random-sale", {"count": "5"}),
                ("/admin/restore/1", {}),
                ("/admin/restore-all", {}),
            ):
                r_post = mc.post(path, data=payload, follow_redirects=False)
                assert r_post.status_code == 302 and "/admin/login" in r_post.headers["Location"]
            assert mock_catalog.count_discounted() == 0

            # Sai mật khẩu -> 401 và vẫn bị chặn
            r_bad = _login_mock_admin(mc, password="wrong-password")
            assert r_bad.status_code == 401
            assert mc.get("/admin", follow_redirects=False).status_code == 302

            # Đúng mật khẩu -> truy cập /admin & kích hoạt sale thành công
            r_ok = _login_mock_admin(mc)
            assert r_ok.status_code == 302
            assert mc.get("/admin").status_code == 200
            mc.post("/admin/discount/1", data={"discount_percent": "20"}, follow_redirects=False)
            assert mock_catalog.get(1).is_discounted is True

            # Đăng xuất -> chặn lại ngay
            r_out = mc.post("/admin/logout", follow_redirects=False)
            assert r_out.status_code == 302
            assert mc.get("/admin", follow_redirects=False).status_code == 302
    finally:
        mock_catalog.restore_all_discounts()


def test_svg_no_db_login_preserves_prefs_and_vercel_fast_search(client, monkeypatch):
    from app.models.user import User
    from app.services import live_search_service
    from mock_store.app import catalog as mock_catalog

    # 1. /svg/1.svg không gọi _load_state() (tránh mở 24 kết nối Postgres song song) và có Cache-Control
    def _fail_load():
        raise AssertionError("Không được gọi DB _load_state() khi vẽ ảnh SVG tĩnh")

    monkeypatch.setattr(mock_catalog, "_load_state", _fail_load)
    with mock_app.test_client() as mc:
        r_svg = mc.get("/svg/1.svg")
        assert r_svg.status_code == 200
        assert "max-age=86400" in r_svg.headers.get("Cache-Control", "")

    # 2. Đăng nhập giữ nguyên session preferences_done / show_mock (không bật lại Modal sở thích)
    u = User(email="prefs_test@gmail.com", is_verified=True)
    u.set_password("secret123")
    db_session.add(u)
    db_session.commit()

    client.post("/preferences/skip")
    client.post("/mock-sync/toggle")  # show_mock -> False
    r_login = client.post(
        "/login",
        data={"email": "prefs_test@gmail.com", "password": "secret123"},
        follow_redirects=False,
    )
    assert r_login.status_code == 302
    with client.session_transaction() as sess:
        assert sess.get("preferences_done") is True
        assert sess.get("show_mock") is False

    # 3. Trên Vercel (VERCEL=1), live_search_with_report chỉ gọi Tiki (bỏ qua 3 sàn bị WAF chặn)
    live_search_service._RECENT_LIVE_QUERIES.clear()
    called = []
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(
        live_search_service,
        "_search_tiki",
        lambda q, limit=5, category="": called.append("Tiki") or [],
    )
    monkeypatch.setattr(
        live_search_service,
        "_search_fptshop",
        lambda q, limit=5: called.append("FPT Shop") or [],
    )
    monkeypatch.setattr(
        live_search_service,
        "_search_tgdd",
        lambda q, limit=5: called.append("TGDD") or [],
    )
    monkeypatch.setattr(
        live_search_service,
        "_search_cellphones",
        lambda q, limit=5: called.append("CellphoneS") or [],
    )
    live_search_service.live_search_with_report("macbook")
    assert called == ["Tiki"]
