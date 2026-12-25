from typing import Optional
from app.models import db_session
from app.models.alert import Alert
from app.models.notification import Notification
from app.models.product import Product
from app.services.email_service import format_vnd, send_price_drop_email
from app.utils.logger import get_logger

logger = get_logger(__name__)


def create_or_update_alert(
    user_id: int,
    product_id: int,
    target_price: Optional[float] = None,
    discount_percent: Optional[float] = None,
) -> tuple[Optional[Alert], Optional[str]]:
    """Tạo mới hoặc cập nhật cấu hình cảnh báo giảm giá cho người dùng."""
    product = db_session.get(Product, product_id)
    if not product:
        return None, "Không tìm thấy sản phẩm."

    if (target_price is None or target_price <= 0) and (
        discount_percent is None or discount_percent <= 0 or discount_percent >= 100
    ):
        return None, "Vui lòng nhập giá mục tiêu (> 0) hoặc phần trăm giảm (1% - 99%)."

    alert = (
        db_session.query(Alert)
        .filter_by(user_id=user_id, product_id=product_id)
        .first()
    )
    if alert is None:
        alert = Alert(user_id=user_id, product_id=product_id)
        db_session.add(alert)

    if target_price and target_price > 0:
        alert.target_price = target_price
        alert.discount_percent = None
    else:
        alert.target_price = None
        alert.discount_percent = (
            discount_percent if discount_percent and 0 < discount_percent < 100 else None
        )
    alert.reference_price = product.current_price
    alert.is_active = True
    # Đặt lại trạng thái thông báo khi người dùng thay đổi ngưỡng mới
    alert.is_notified = False
    alert.last_notified_price = None

    db_session.commit()
    logger.info(
        "Cập nhật cảnh báo cho user_id=%s, product_id=%s (ngưỡng=%s)",
        user_id,
        product_id,
        alert.effective_target_price(),
    )
    return alert, None


def evaluate_alerts_for_product(
    product: Product, mail_config: Optional[dict] = None
) -> list[dict]:
    """
    Kiểm tra tất cả cảnh báo đang hoạt động của sản phẩm sau khi cập nhật giá.
    Gửi email qua Gmail SMTP nếu đạt ngưỡng và chưa gửi trùng lặp.
    """
    triggered_results: list[dict] = []
    alerts = (
        db_session.query(Alert)
        .filter_by(product_id=product.id, is_active=True)
        .all()
    )

    for alert in alerts:
        if not alert.should_trigger(product.current_price):
            continue

        threshold = alert.effective_target_price() or product.current_price
        sale_info = product.get_sale_info()
        sent, detail = send_price_drop_email(
            recipient_email=alert.user.email,
            product_name=product.name,
            platform=product.platform,
            product_url=product.url,
            current_price=product.current_price,
            target_price=threshold,
            mail_config=mail_config,
            sale_info=sale_info,
        )
        if sent:
            alert.mark_notified(product.current_price)
            msg = f"Giảm còn {format_vnd(product.current_price)} (ngưỡng {format_vnd(threshold)})"
            if sale_info and sale_info.get("is_active") and sale_info.get("quantity") is not None:
                msg += f" — còn {sale_info['remaining']}/{sale_info['quantity']} suất"
            db_session.add(
                Notification(
                    user_id=alert.user_id,
                    product_id=product.id,
                    product_name=product.name,
                    platform=product.platform,
                    new_price=product.current_price,
                    target_price=threshold,
                    message=msg,
                )
            )
            db_session.commit()

        triggered_results.append(
            {
                "alert_id": alert.id,
                "email": alert.user.email,
                "sent": sent,
                "detail": detail,
            }
        )

    return triggered_results
