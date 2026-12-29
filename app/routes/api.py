from flask import Blueprint, current_app, g, jsonify

from app.utils.datetime_utils import format_vn_datetime
from app.models import db_session
from app.models.notification import Notification
from app.models.product import Product
from app.services.mock_sync_service import pop_recent_drops, sync_mock_changes

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/products/<int:product_id>/history")
def product_history(product_id: int):
    """Trả về chuỗi dữ liệu lịch sử giá dạng JSON cho biểu đồ Chart.js."""
    product = db_session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Không tìm thấy sản phẩm"}), 404

    if not current_app.config.get("TESTING"):
        from app.services.recommendation_service import is_real_product
        from app.services.mock_sync_service import sync_single_mock_product

        if not is_real_product(product):
            sync_single_mock_product(product)

    labels = [format_vn_datetime(h.recorded_at, "%d/%m %H:%M") for h in product.price_histories]
    prices = [h.price for h in product.price_histories]
    notes = [h.note or "" for h in product.price_histories]

    sale_raw = product.get_sale_info()
    sale_payload = None
    if sale_raw:
        sale_payload = {
            "is_active": sale_raw["is_active"],
            "quantity": sale_raw["quantity"],
            "sold": sale_raw["sold"],
            "remaining": sale_raw["remaining"],
            "sold_percent": sale_raw["sold_percent"],
            "start_vn": format_vn_datetime(sale_raw["start_at"], "%H:%M %d/%m/%Y") if sale_raw["start_at"] else None,
            "end_vn": format_vn_datetime(sale_raw["end_at"], "%H:%M %d/%m/%Y") if sale_raw["end_at"] else None,
            "end_iso": sale_raw["end_iso"],
        }

    return jsonify(
        {
            "product_id": product.id,
            "name": product.name,
            "platform": product.platform,
            "current_price": product.current_price,
            "stats": product.get_price_stats(),
            "discount_info": product.get_discount_info(),
            "sale_info": sale_payload,
            "labels": labels,
            "prices": prices,
            "notes": notes,
        }
    )


@api_bp.route("/mock-sync/poll")
def mock_sync_poll():
    """Đồng bộ nhanh thay đổi từ MockStore (:5001) và trả về danh sách SP vừa giảm giá để hiện Toast."""
    mail_config = {
        "MAIL_SERVER": current_app.config.get("MAIL_SERVER"),
        "MAIL_PORT": current_app.config.get("MAIL_PORT"),
        "MAIL_USE_TLS": current_app.config.get("MAIL_USE_TLS"),
        "MAIL_USERNAME": current_app.config.get("MAIL_USERNAME"),
        "MAIL_PASSWORD": current_app.config.get("MAIL_PASSWORD"),
        "MAIL_SENDER_NAME": current_app.config.get("MAIL_SENDER_NAME"),
    }
    sync_mock_changes(mail_config=mail_config)
    drops = pop_recent_drops()
    unread_count = 0
    if g.user:
        unread_count = (
            db_session.query(Notification)
            .filter_by(user_id=g.user.id, is_read=False)
            .count()
        )
    return jsonify({"drops": drops, "unread_notifications": unread_count})


@api_bp.route("/notifications")
def list_notifications():
    if not g.user:
        return jsonify({"unread_count": 0, "items": []})
    items = (
        db_session.query(Notification)
        .filter_by(user_id=g.user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    unread_count = (
        db_session.query(Notification)
        .filter_by(user_id=g.user.id, is_read=False)
        .count()
    )
    return jsonify({"unread_count": unread_count, "items": [n.to_dict() for n in items]})


@api_bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
def mark_notification_read(notif_id: int):
    if not g.user:
        return jsonify({"ok": False}), 401
    notif = db_session.query(Notification).filter_by(id=notif_id, user_id=g.user.id).first()
    if notif and not notif.is_read:
        notif.is_read = True
        db_session.commit()
    unread_count = (
        db_session.query(Notification)
        .filter_by(user_id=g.user.id, is_read=False)
        .count()
    )
    return jsonify({"ok": True, "unread_count": unread_count})


@api_bp.route("/notifications/read-all", methods=["POST"])
def mark_all_notifications_read():
    if not g.user:
        return jsonify({"ok": False}), 401
    db_session.query(Notification).filter_by(user_id=g.user.id, is_read=False).update(
        {"is_read": True}
    )
    db_session.commit()
    return jsonify({"ok": True, "unread_count": 0})


@api_bp.route("/notifications/clear", methods=["POST"])
def clear_notifications():
    if not g.user:
        return jsonify({"ok": False}), 401
    db_session.query(Notification).filter_by(user_id=g.user.id).delete()
    db_session.commit()
    return jsonify({"ok": True, "unread_count": 0})
