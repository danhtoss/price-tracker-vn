from datetime import datetime, timezone
from typing import Optional

from app.crawlers import CrawlerError, get_price
from app.models import db_session
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.services.alert_service import evaluate_alerts_for_product
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _apply_sale_fields(product: Product, data) -> None:
    product.sale_quantity = data.sale_quantity
    product.sale_sold = data.sale_sold if data.sale_quantity is not None else None
    product.sale_start_at = _parse_iso_dt(data.sale_start_at)
    product.sale_end_at = _parse_iso_dt(data.sale_end_at)
    if getattr(data, "original_price", None) is not None:
        product.original_price = data.original_price
    if getattr(data, "sold_count", None) is not None:
        product.sold_count = data.sold_count


def add_product_from_url(url: str) -> tuple[Optional[Product], Optional[str]]:
    """
    Thu thập thông tin sản phẩm từ URL và lưu vào CSDL.
    Nếu URL đã tồn tại, cập nhật giá mới nhất.
    """
    clean_url = (url or "").strip()
    if not clean_url:
        return None, "Vui lòng nhập đường dẫn sản phẩm."

    existing = db_session.query(Product).filter_by(url=clean_url).first()
    try:
        data = get_price(clean_url)
    except CrawlerError as exc:
        logger.warning("Không thể thu thập URL %s: %s", clean_url, exc)
        return None, str(exc)
    except Exception as exc:
        logger.exception("Lỗi không xác định khi thu thập URL %s: %s", clean_url, exc)
        return None, f"Lỗi hệ thống khi thu thập dữ liệu: {exc}"

    now = datetime.now(timezone.utc)
    from app.services.recommendation_service import infer_category_and_brand

    inferred_cat, inferred_brand = infer_category_and_brand(data.name)
    category = data.category or inferred_cat
    brand = data.brand or inferred_brand

    if existing:
        existing.name = data.name
        existing.image_url = data.image_url or existing.image_url
        existing.category = category or existing.category
        existing.brand = brand or existing.brand
        existing.current_price = data.price
        existing.updated_at = now
        _apply_sale_fields(existing, data)
        product = existing
        note = "Cập nhật từ URL"
    else:
        product = Product(
            url=data.url,
            name=data.name,
            image_url=data.image_url,
            platform=data.platform,
            category=category,
            brand=brand,
            current_price=data.price,
            created_at=now,
            updated_at=now,
        )
        _apply_sale_fields(product, data)
        db_session.add(product)
        db_session.flush()
        note = "Thêm mới sản phẩm"

    history = PriceHistory(
        product_id=product.id,
        price=data.price,
        recorded_at=now,
        note=note,
    )
    db_session.add(history)
    db_session.commit()
    logger.info("Đã lưu sản phẩm '%s' (%s) - Giá: %.0f₫", product.name, product.platform, product.current_price)
    return product, None


def update_product_price(
    product: Product, mail_config: Optional[dict] = None
) -> tuple[bool, str, list[dict]]:
    """Thu thập lại giá hiện tại cho một sản phẩm và kiểm tra cảnh báo."""
    try:
        data = get_price(product.url)
    except CrawlerError as exc:
        logger.error("Cập nhật giá thất bại cho product_id=%s (%s): %s", product.id, product.url, exc)
        return False, str(exc), []
    except Exception as exc:
        logger.exception("Lỗi hệ thống khi cập nhật product_id=%s: %s", product.id, exc)
        return False, f"Lỗi hệ thống: {exc}", []

    now = datetime.now(timezone.utc)
    product.current_price = data.price
    product.updated_at = now
    _apply_sale_fields(product, data)
    db_session.add(
        PriceHistory(
            product_id=product.id,
            price=data.price,
            recorded_at=now,
            note="Cập nhật định kỳ",
        )
    )
    db_session.commit()

    alerts_triggered = evaluate_alerts_for_product(product, mail_config=mail_config)
    return True, f"Đã cập nhật giá mới: {data.price:,.0f}₫", alerts_triggered


def update_all_products(mail_config: Optional[dict] = None) -> dict:
    """Cập nhật giá cho toàn bộ sản phẩm trong CSDL (được gọi bởi bộ lập lịch)."""
    products = db_session.query(Product).all()
    summary = {"total": len(products), "success": 0, "failed": 0, "alerts_sent": 0}

    for product in products:
        ok, _, triggered = update_product_price(product, mail_config=mail_config)
        if ok:
            summary["success"] += 1
            summary["alerts_sent"] += sum(1 for item in triggered if item["sent"])
        else:
            summary["failed"] += 1

    logger.info("Hoàn tất cập nhật định kỳ: %s", summary)
    return summary


def simulate_sale_drop(
    product_id: int,
    new_price: Optional[float] = None,
    discount_percent: float = 15.0,
    note: str = "Flash Sale (Demo)",
    mail_config: Optional[dict] = None,
) -> tuple[Optional[Product], list[dict], Optional[str]]:
    """
    Kịch bản mô phỏng sự kiện giảm giá (Flash Sale / Xả kho) phục vụ trình diễn trực tiếp:
    Giảm giá sản phẩm, ghi nhận lịch sử giá mới và kích hoạt kiểm tra gửi email Gmail.
    """
    product = db_session.get(Product, product_id)
    if not product:
        return None, [], "Không tìm thấy sản phẩm."

    if new_price is not None and new_price > 0:
        sale_price = float(new_price)
    else:
        if not (0 < discount_percent < 100):
            return None, [], "Phần trăm giảm giá phải nằm trong khoảng từ 1% đến 99%."
        sale_price = round(product.current_price * (1 - discount_percent / 100.0), -3)

    now = datetime.now(timezone.utc)
    product.current_price = sale_price
    product.updated_at = now
    db_session.add(
        PriceHistory(
            product_id=product.id,
            price=sale_price,
            recorded_at=now,
            note=note,
        )
    )
    db_session.commit()
    logger.info(
        "Mô phỏng giảm giá cho '%s': %.0f₫ (%s)",
        product.name,
        sale_price,
        note,
    )

    triggered = evaluate_alerts_for_product(product, mail_config=mail_config)
    return product, triggered, None
