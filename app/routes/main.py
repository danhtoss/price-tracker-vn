import math
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import case, or_

from app.models import db_session
from app.models.alert import Alert
from app.models.product import Product
from app.routes.auth import login_required
from app.services.alert_service import create_or_update_alert
from app.services.product_service import (
    add_product_from_url,
    simulate_sale_drop,
    update_product_price,
)
from app.services.recommendation_service import (
    build_price_comparison,
    infer_category_and_brand,
    is_accessory_name,
    is_real_product,
    recommend_for_preferences,
    recommend_for_product,
)
from app.services.live_search_service import _MIN_PRICE_BY_CATEGORY
from app.utils.text_utils import matches_vi_query, normalize_vi

main_bp = Blueprint("main", __name__)
PER_PAGE = 24
MOCK_STORE_PLATFORMS = {"TechZone", "MegaMart", "DigiStore", "SmartBuy", "VNShop"}


@main_bp.app_context_processor
def inject_preferences_context():
    """Cung cấp danh sách danh mục, cửa hàng và sở thích hiện tại cho Modal trên navbar."""
    platforms = [
        row[0]
        for row in db_session.query(Product.platform).distinct().order_by(Product.platform).all()
        if row[0]
    ]
    categories = [
        row[0]
        for row in db_session.query(Product.category).distinct().order_by(Product.category).all()
        if row[0]
    ]
    if not categories:
        categories = ["Điện thoại", "Laptop", "Tai nghe", "Máy tính bảng", "Đồng hồ thông minh"]
    import os
    from app.models.notification import Notification

    modal_real_platforms = [p for p in platforms if p not in MOCK_STORE_PLATFORMS]
    modal_mock_platforms = [p for p in platforms if p in MOCK_STORE_PLATFORMS]
    user_notifications = []
    unread_notification_count = 0
    if g.user:
        user_notifications = (
            db_session.query(Notification)
            .filter_by(user_id=g.user.id)
            .order_by(Notification.created_at.desc())
            .limit(15)
            .all()
        )
        unread_notification_count = (
            db_session.query(Notification)
            .filter_by(user_id=g.user.id, is_read=False)
            .count()
        )
    from app.services.mock_sync_service import get_mock_store_url

    mock_store_url = get_mock_store_url() or ""
    if not os.getenv("VERCEL") and not os.getenv("MOCK_STORE_URL"):
        mock_store_url = "http://127.0.0.1:5001"
    return {
        "modal_platforms": platforms,
        "modal_real_platforms": modal_real_platforms,
        "modal_mock_platforms": modal_mock_platforms,
        "modal_categories": categories,
        "user_prefs": session.get("preferences", {}),
        "user_notifications": user_notifications,
        "unread_notification_count": unread_notification_count,
        "mock_store_url": mock_store_url,
        "is_vercel": bool(os.getenv("VERCEL")),
    }


def _get_mail_config() -> dict:
    return {
        "MAIL_SERVER": current_app.config.get("MAIL_SERVER"),
        "MAIL_PORT": current_app.config.get("MAIL_PORT"),
        "MAIL_USE_TLS": current_app.config.get("MAIL_USE_TLS"),
        "MAIL_USERNAME": current_app.config.get("MAIL_USERNAME"),
        "MAIL_PASSWORD": current_app.config.get("MAIL_PASSWORD"),
        "MAIL_SENDER_NAME": current_app.config.get("MAIL_SENDER_NAME"),
    }


@main_bp.route("/preferences", methods=["POST"])
def save_preferences():
    """Lưu sở thích sản phẩm/danh mục và cửa hàng vào session."""
    categories = [c.strip() for c in request.form.getlist("categories") if c.strip()]
    platforms = [p.strip() for p in request.form.getlist("platforms") if p.strip()]
    keyword = request.form.get("keyword", "").strip()

    session["preferences"] = {
        "categories": categories,
        "platforms": platforms,
        "keyword": keyword,
    }
    session["preferences_done"] = True
    if any(p in MOCK_STORE_PLATFORMS for p in platforms):
        session["show_mock"] = True
    flash("Đã lưu sở thích theo dõi của bạn!", "success")
    return redirect(url_for("main.index"))


@main_bp.route("/preferences/skip", methods=["POST"])
def skip_preferences():
    """Bỏ qua Modal hỏi nhu cầu lần đầu và lưu trạng thái vào session."""
    session["preferences_done"] = True
    return redirect(url_for("main.index"))


@main_bp.route("/")
def index():
    """Trang chủ hiển thị danh sách sản phẩm theo dõi, bộ lọc nhiều sàn và phân trang."""
    has_explicit_filter = any(
        k in request.args for k in ("platform", "category", "q", "reset")
    )
    prefs = session.get("preferences", {})

    if request.args.get("reset") == "1":
        selected_platforms = []
        selected_category = ""
        selected_categories = []
        search_query = ""
    elif has_explicit_filter:
        selected_platforms = [p.strip() for p in request.args.getlist("platform") if p.strip()]
        selected_category = request.args.get("category", "").strip()
        selected_categories = [selected_category] if selected_category else []
        search_query = request.args.get("q", "").strip()
    else:
        selected_platforms = prefs.get("platforms", [])
        pref_cats = prefs.get("categories", [])
        selected_categories = pref_cats
        selected_category = pref_cats[0] if len(pref_cats) == 1 else ""
        search_query = prefs.get("keyword", "")

    page = max(1, request.args.get("page", 1, type=int))
    sort_by = request.args.get("sort", "newest").strip()
    show_mock = session.get("show_mock", True)

    if show_mock and not current_app.config.get("TESTING"):
        try:
            from app.services.mock_sync_service import sync_mock_changes

            sync_mock_changes(mail_config=_get_mail_config(), timeout=2)
        except Exception:
            pass

    mock_url_filter = or_(
        Product.platform.in_(MOCK_STORE_PLATFORMS),
        Product.url.like("http://127.0.0.1:5001%"),
        Product.url.like("/mock-store/%"),
    )
    query = db_session.query(Product)
    if not show_mock:
        query = query.filter(~mock_url_filter)
    if selected_platforms:
        query = query.filter(Product.platform.in_(selected_platforms))
    if selected_categories:
        query = query.filter(Product.category.in_(selected_categories))

    real_first_expr = case((mock_url_filter, 1), else_=0)
    if sort_by == "price_asc":
        order_cols = (real_first_expr.asc(), Product.current_price.asc())
    elif sort_by == "price_desc":
        order_cols = (real_first_expr.asc(), Product.current_price.desc())
    else:
        order_cols = (real_first_expr.asc(), Product.updated_at.desc())
    ordered_query = query.order_by(*order_cols)

    live_report = None
    if search_query:
        only_mock_selected = bool(selected_platforms) and set(selected_platforms).issubset(
            MOCK_STORE_PLATFORMS
        )
        if page == 1 and not current_app.config.get("TESTING") and not only_mock_selected:
            from app.services.live_search_service import live_search_with_report

            force_refresh = request.args.get("refresh") == "1"
            _, live_report = live_search_with_report(
                search_query,
                max_per_platform=5,
                force_refresh=force_refresh,
                category=selected_category,
            )

        matched = [
            p
            for p in ordered_query.all()
            if matches_vi_query(f"{p.name} {p.category or ''} {p.brand or ''}", search_query)
        ]
        # Loại bỏ phụ kiện & sản phẩm sai phân khúc/giá rác khi người dùng không chủ động tìm phụ kiện
        if not is_accessory_name(search_query) and selected_category != "Phụ kiện":
            query_cat = selected_category or infer_category_and_brand(search_query)[0] or ""
            min_cat_price = _MIN_PRICE_BY_CATEGORY.get(query_cat, 0.0)
            matched = [
                p
                for p in matched
                if not is_accessory_name(p.name)
                and (min_cat_price <= 0 or p.current_price >= min_cat_price)
                and (not query_cat or not p.category or p.category == query_cat)
            ]
        all_matched = list(matched)
        # Khi tìm kiếm không chọn riêng cửa hàng MockStore, ưu tiên chỉ hiện sản phẩm thật ở danh sách thẻ
        if not selected_platforms:
            real_matched = [p for p in matched if is_real_product(p)]
            if real_matched:
                matched = real_matched
        if sort_by == "price_asc":
            matched.sort(key=lambda p: (not is_real_product(p), p.current_price))
        elif sort_by == "price_desc":
            matched.sort(key=lambda p: (not is_real_product(p), -p.current_price))
        else:
            matched.sort(
                key=lambda p: (
                    not is_real_product(p),
                    -(p.updated_at.timestamp() if p.updated_at else 0),
                )
            )
        comparison_groups = build_price_comparison(all_matched)
        total_count = len(matched)
        total_pages = max(1, math.ceil(total_count / PER_PAGE))
        page = min(page, total_pages)
        products = matched[(page - 1) * PER_PAGE : page * PER_PAGE]
    else:
        if has_explicit_filter and request.args.get("reset") != "1" and (selected_categories or selected_platforms):
            comparison_groups = build_price_comparison(ordered_query.limit(200).all())
        else:
            comparison_groups = []
        total_count = query.count()
        total_pages = max(1, math.ceil(total_count / PER_PAGE))
        page = min(page, total_pages)
        products = ordered_query.offset((page - 1) * PER_PAGE).limit(PER_PAGE).all()

    platform_query = db_session.query(Product.platform).distinct()
    if not show_mock:
        platform_query = platform_query.filter(~mock_url_filter)
    platforms = [row[0] for row in platform_query.order_by(Product.platform).all() if row[0]]
    real_platforms = [p for p in platforms if p not in MOCK_STORE_PLATFORMS]
    mock_platforms = [p for p in platforms if p in MOCK_STORE_PLATFORMS]
    categories = [
        row[0]
        for row in db_session.query(Product.category).distinct().order_by(Product.category).all()
        if row[0]
    ]

    watched_alerts = []
    user_alerts = {}
    if g.user:
        watched_alerts = [
            a
            for a in db_session.query(Alert)
            .filter_by(user_id=g.user.id)
            .order_by(Alert.created_at.desc())
            .all()
            if a.product is not None
        ]
        user_alerts = {a.product_id: a for a in watched_alerts}

    has_prefs = bool(
        prefs.get("categories") or prefs.get("platforms") or prefs.get("keyword") or search_query
    )
    ref_price = None
    if products:
        prices_sorted = sorted(p.current_price for p in products if p.current_price > 0)
        if prices_sorted:
            ref_price = prices_sorted[len(prices_sorted) // 2]

    recommendations = (
        recommend_for_preferences(
            categories=(
                [selected_category]
                if selected_category
                else ([] if search_query else prefs.get("categories", []))
            ),
            platforms=(
                selected_platforms
                if selected_platforms
                else ([] if search_query else prefs.get("platforms", []))
            ),
            keyword=search_query or prefs.get("keyword", ""),
            limit=4,
            include_mock=show_mock,
            reference_price=ref_price,
            exclude_ids={p.id for p in products} if len(products) <= 3 else None,
        )
        if has_prefs
        else []
    )

    show_onboarding = not session.get("preferences_done", False)

    return render_template(
        "index.html",
        products=products,
        total_count=total_count,
        page=page,
        total_pages=total_pages,
        platforms=platforms,
        real_platforms=real_platforms,
        mock_platforms=mock_platforms,
        categories=categories,
        selected_platforms=selected_platforms,
        selected_category=selected_category,
        search_query=search_query,
        sort_by=sort_by,
        user_alerts=user_alerts,
        watched_alerts=watched_alerts,
        recommendations=recommendations,
        comparison_groups=comparison_groups,
        live_report=live_report,
        show_onboarding=show_onboarding,
        show_mock=show_mock,
    )


@main_bp.route("/mock-sync/import", methods=["POST"])
def import_mock_store():
    """Nhập danh mục 1.000 sản phẩm từ MockStore (:5001) vào CSDL chính."""
    from app.services.mock_sync_service import sync_initial_catalog

    added, error = sync_initial_catalog()
    if error:
        flash(error, "danger")
    else:
        session["show_mock"] = True
        flash(f"Đã đồng bộ {added} sản phẩm mới từ MockStore (:5001)!", "success")
    return redirect(url_for("main.index"))


@main_bp.route("/mock-sync/toggle", methods=["POST"])
def toggle_mock_store():
    """Bật/tắt hiển thị sản phẩm ảo từ MockStore (:5001) trên trang chủ."""
    current = session.get("show_mock", True)
    session["show_mock"] = not current
    next_url = request.form.get("next", "")
    # Chỉ cho phép redirect nội bộ (bắt đầu bằng '/' và không phải '//')
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(url_for("main.index"))


@main_bp.route("/products/add", methods=["POST"])
@login_required
def add_product():
    """Thêm sản phẩm mới từ đường dẫn URL người dùng dán vào."""
    url = request.form.get("url", "")
    product, error = add_product_from_url(url)
    if error:
        flash(error, "danger")
        return redirect(url_for("main.index"))

    flash(f"Đã thêm/cập nhật sản phẩm: {product.name}", "success")
    return redirect(url_for("main.product_detail", product_id=product.id))


@main_bp.route("/products/<int:product_id>")
def product_detail(product_id: int):
    """Trang chi tiết sản phẩm: biểu đồ lịch sử giá, thống kê min/max/avg và cài đặt cảnh báo."""
    product = db_session.get(Product, product_id)
    if not product:
        flash("Không tìm thấy sản phẩm.", "warning")
        return redirect(url_for("main.index"))

    if not current_app.config.get("TESTING"):
        if not is_real_product(product):
            from app.services.mock_sync_service import sync_single_mock_product

            sync_single_mock_product(product, mail_config=_get_mail_config())
        elif product.original_price is None and product.sold_count is None:
            try:
                from app.crawlers import get_price

                crawled = get_price(product.url)
                changed = False
                if crawled.original_price is not None:
                    product.original_price = crawled.original_price
                    changed = True
                if crawled.sold_count is not None:
                    product.sold_count = crawled.sold_count
                    changed = True
                if changed:
                    db_session.commit()
            except Exception:
                pass

    stats = product.get_price_stats()
    discount_info = product.get_discount_info()
    user_alert = None
    if g.user:
        user_alert = (
            db_session.query(Alert)
            .filter_by(user_id=g.user.id, product_id=product.id)
            .first()
        )

    similar_products = recommend_for_product(product, limit=4)

    return render_template(
        "product_detail.html",
        product=product,
        stats=stats,
        discount=discount_info,
        user_alert=user_alert,
        similar_products=similar_products,
    )


@main_bp.route("/products/<int:product_id>/refresh", methods=["POST"])
@login_required
def refresh_product(product_id: int):
    """Thu thập lại giá hiện tại ngay lập tức cho một sản phẩm."""
    product = db_session.get(Product, product_id)
    if not product:
        flash("Không tìm thấy sản phẩm.", "warning")
        return redirect(url_for("main.index"))

    ok, message, triggered = update_product_price(product, mail_config=_get_mail_config())
    flash(message, "success" if ok else "danger")
    for item in triggered:
        flash(item["detail"], "info" if item["sent"] else "warning")
    return redirect(url_for("main.product_detail", product_id=product.id))


@main_bp.route("/products/<int:product_id>/simulate-sale", methods=["POST"])
@login_required
def simulate_sale(product_id: int):
    """Kích hoạt kịch bản Flash Sale (Demo) giảm giá sâu để kiểm tra biểu đồ và Gmail."""
    custom_price_raw = request.form.get("sale_price", "").strip()
    discount_raw = request.form.get("discount_percent", "15").strip()
    note = request.form.get("note", "Flash Sale (Demo)").strip() or "Flash Sale (Demo)"

    try:
        sale_price = float(custom_price_raw) if custom_price_raw else None
        discount_pct = float(discount_raw) if discount_raw else 15.0
    except ValueError:
        flash("Giá trị giảm giá không hợp lệ.", "danger")
        return redirect(url_for("main.product_detail", product_id=product_id))

    product, triggered, error = simulate_sale_drop(
        product_id=product_id,
        new_price=sale_price,
        discount_percent=discount_pct,
        note=note,
        mail_config=_get_mail_config(),
    )
    if error:
        flash(error, "danger")
        return redirect(url_for("main.index"))

    flash(
        f"Đã kích hoạt kịch bản '{note}'! Giá mới: {product.current_price:,.0f}₫".replace(",", "."),
        "success",
    )
    for item in triggered:
        flash(f"Cảnh báo Email: {item['detail']}", "info" if item["sent"] else "warning")
    return redirect(url_for("main.product_detail", product_id=product.id))


@main_bp.route("/products/<int:product_id>/alert", methods=["POST"])
@login_required
def set_alert(product_id: int):
    """Lưu hoặc cập nhật ngưỡng cảnh báo giảm giá chỉ cho Gmail đang đăng nhập."""
    target_raw = request.form.get("target_price", "").strip()
    discount_raw = request.form.get("discount_percent", "").strip()

    try:
        target_price = float(target_raw) if target_raw else None
        discount_percent = float(discount_raw) if discount_raw else None
    except ValueError:
        flash("Giá mục tiêu hoặc phần trăm giảm phải là số hợp lệ.", "danger")
        return redirect(url_for("main.product_detail", product_id=product_id))

    alert, error = create_or_update_alert(
        user_id=g.user.id,
        product_id=product_id,
        target_price=target_price,
        discount_percent=discount_percent,
    )
    if error:
        flash(error, "danger")
    else:
        threshold = alert.effective_target_price()
        flash(
            f"Đã lưu sản phẩm quan tâm và đặt cảnh báo cho {g.user.email} khi giá giảm xuống dưới {threshold:,.0f}₫.".replace(",", "."),
            "success",
        )
    return redirect(url_for("main.product_detail", product_id=product_id))


@main_bp.route("/products/<int:product_id>/delete", methods=["POST"])
@login_required
def delete_product(product_id: int):
    """Xóa sản phẩm khỏi danh sách theo dõi."""
    product = db_session.get(Product, product_id)
    if product:
        name = product.name
        db_session.delete(product)
        db_session.commit()
        flash(f"Đã xóa sản phẩm '{name}'.", "info")
    return redirect(url_for("main.index"))


@main_bp.route("/alerts")
@login_required
def list_alerts():
    """Trang quản lý tất cả cảnh báo giảm giá của người dùng hiện tại."""
    alerts = (
        db_session.query(Alert)
        .filter_by(user_id=g.user.id)
        .order_by(Alert.created_at.desc())
        .all()
    )
    return render_template("alerts.html", alerts=alerts)


@main_bp.route("/alerts/<int:alert_id>/toggle", methods=["POST"])
@login_required
def toggle_alert(alert_id: int):
    """Bật/tắt trạng thái hoạt động của một cảnh báo."""
    alert = db_session.get(Alert, alert_id)
    if alert and alert.user_id == g.user.id:
        alert.is_active = not alert.is_active
        db_session.commit()
        flash("Đã cập nhật trạng thái cảnh báo.", "info")
    return redirect(url_for("main.list_alerts"))


@main_bp.route("/alerts/<int:alert_id>/delete", methods=["POST"])
@login_required
def delete_alert(alert_id: int):
    """Xóa một cảnh báo / sản phẩm quan tâm thuộc người dùng hiện tại."""
    alert = db_session.get(Alert, alert_id)
    if alert and alert.user_id == g.user.id:
        db_session.delete(alert)
        db_session.commit()
        flash("Đã xóa sản phẩm khỏi danh sách quan tâm.", "info")
    return redirect(url_for("main.list_alerts"))
