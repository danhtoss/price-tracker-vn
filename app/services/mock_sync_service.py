from datetime import datetime, timezone
import os
from threading import Lock
from typing import Optional
import requests

from app.models import db_session
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.services.alert_service import evaluate_alerts_for_product
from app.utils.datetime_utils import format_vn_datetime
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_MOCK_STORE_URL = "http://127.0.0.1:5001"
DEFAULT_VERCEL_MOCK_STORE_URL = "https://mock-store-vn.vercel.app"
_sync_lock = Lock()
_last_sync_iso: Optional[str] = None
_recent_drops: list[dict] = []


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    """Chuyển chuỗi ISO thành UTC datetime (tz-aware)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def pop_recent_drops() -> list[dict]:
    """Lấy và xóa hàng đợi các sản phẩm vừa giảm giá để hiển thị Toast trên giao diện."""
    with _sync_lock:
        items = list(_recent_drops)
        _recent_drops.clear()
        return items


def get_mock_store_url(base_url: Optional[str] = None) -> Optional[str]:
    """Lấy URL MockStore (ưu tiên tham số -> MOCK_STORE_URL -> domain Vercel mặc định -> local :5001)."""
    if base_url and base_url.strip():
        return base_url.strip().rstrip("/")
    env_url = os.getenv("MOCK_STORE_URL", "").strip().rstrip("/")
    if env_url:
        return env_url
    if os.getenv("VERCEL"):
        return DEFAULT_VERCEL_MOCK_STORE_URL
    return DEFAULT_MOCK_STORE_URL


def sync_mock_changes(
    base_url: Optional[str] = None,
    mail_config: Optional[dict] = None,
    timeout: int = 4,
) -> dict:
    """
    Đồng bộ các thay đổi giá từ MockStore (local :5001 hoặc MOCK_STORE_URL từ xa).
    Tự động cập nhật Product, ghi PriceHistory và kích hoạt evaluate_alerts_for_product() gửi Gmail.
    """
    global _last_sync_iso
    target_url = get_mock_store_url(base_url)
    if not target_url:
        return {"reachable": False, "updated": 0, "drops": []}

    with _sync_lock:
        params = {"since": _last_sync_iso} if _last_sync_iso else {}
        try:
            resp = requests.get(
                f"{target_url}/api/products/changes",
                params=params,
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException:
            return {"reachable": False, "updated": 0, "drops": []}

        server_time = payload.get("server_time")
        items = payload.get("items", [])
        now = datetime.now(timezone.utc)
        drops_found: list[dict] = []
        updated_count = 0

        for item in items:
            url = item.get("url")
            new_price = float(item.get("current_price", 0))
            if not url or new_price <= 0:
                continue

            sale_qty = item.get("sale_quantity")
            sale_sold = int(item.get("sale_sold", 0)) if sale_qty is not None else None
            sale_start = _parse_iso_dt(item.get("sale_start_at"))
            sale_end = _parse_iso_dt(item.get("sale_end_at"))

            product = db_session.query(Product).filter_by(url=url).first()
            orig_price = float(item.get("original_price", new_price))
            if not product:
                product = Product(
                    url=url,
                    name=item["name"],
                    image_url=item.get("image_url"),
                    platform=item.get("platform", "MockStore"),
                    category=item.get("category"),
                    brand=item.get("brand"),
                    current_price=orig_price,
                    original_price=orig_price,
                    sold_count=sale_sold,
                    created_at=now,
                    updated_at=now,
                )
                db_session.add(product)
                db_session.flush()
                if orig_price > new_price:
                    db_session.add(
                        PriceHistory(
                            product_id=product.id,
                            price=orig_price,
                            recorded_at=now,
                            note="Giá gốc MockStore (:5001)",
                        )
                    )

            old_price = product.current_price
            price_changed = abs(old_price - new_price) >= 1
            sale_changed = (
                product.sale_quantity != sale_qty
                or product.sale_sold != sale_sold
                or product.original_price != orig_price
                or _as_utc(product.sale_start_at) != sale_start
                or _as_utc(product.sale_end_at) != sale_end
            )
            if not price_changed and not sale_changed:
                continue

            product.original_price = orig_price
            product.sold_count = sale_sold
            product.sale_quantity = sale_qty
            product.sale_sold = sale_sold
            product.sale_start_at = sale_start
            product.sale_end_at = sale_end
            product.updated_at = now

            if not price_changed:
                db_session.commit()
                updated_count += 1
                continue

            product.current_price = new_price
            if new_price < old_price:
                parts = []
                if sale_qty is not None:
                    parts.append(f"SL: {sale_qty} suất")
                if sale_end is not None:
                    parts.append(f"đến {format_vn_datetime(sale_end, '%H:%M %d/%m')}")
                detail = f" — {', '.join(parts)}" if parts else ""
                note = f"Flash Sale MockStore (:5001){detail}"
            else:
                note = "Khôi phục giá MockStore"

            db_session.add(
                PriceHistory(
                    product_id=product.id,
                    price=new_price,
                    recorded_at=now,
                    note=note,
                )
            )
            db_session.commit()
            updated_count += 1

            if new_price < old_price:
                evaluate_alerts_for_product(product, mail_config=mail_config)
                sale_remaining = (
                    max(0, int(sale_qty) - int(sale_sold or 0))
                    if sale_qty is not None
                    else None
                )
                drop_info = {
                    "product_id": product.id,
                    "name": product.name,
                    "platform": product.platform,
                    "old_price": old_price,
                    "new_price": new_price,
                    "sale_quantity": sale_qty,
                    "sale_sold": sale_sold,
                    "sale_remaining": sale_remaining,
                    "sale_end_at": sale_end.isoformat() if sale_end else None,
                }
                drops_found.append(drop_info)
                _recent_drops.append(drop_info)

        if server_time:
            _last_sync_iso = server_time

        if updated_count:
            logger.info("Đồng bộ MockStore (:5001): cập nhật %s SP, %s SP giảm giá.", updated_count, len(drops_found))

        return {"reachable": True, "updated": updated_count, "drops": drops_found}


def sync_initial_catalog(
    base_url: Optional[str] = None,
    per_page: int = 1000,
    timeout: int = 15,
) -> tuple[int, Optional[str]]:
    """Nhập nhanh toàn bộ danh mục 1.000 SP từ MockStore (local :5001 hoặc MOCK_STORE_URL) vào CSDL chính."""
    target_url = get_mock_store_url(base_url)
    if not target_url:
        return 0, "Chưa cấu hình biến môi trường MOCK_STORE_URL trên Vercel."
    try:
        resp = requests.get(
            f"{target_url}/api/products",
            params={"page": 1, "per_page": per_page},
            timeout=timeout,
        )
        resp.raise_for_status()
        items = resp.json().get("items", [])
    except requests.RequestException as exc:
        return 0, f"Không kết nối được MockStore ({target_url}): {exc}"

    existing_urls = {row[0] for row in db_session.query(Product.url).all()}
    now = datetime.now(timezone.utc)
    added = 0
    for item in items:
        url = item.get("url")
        if not url or url in existing_urls:
            continue
        price = float(item["current_price"])
        sale_qty = item.get("sale_quantity")
        sale_sold = int(item.get("sale_sold", 0)) if sale_qty is not None else None
        product = Product(
            url=url,
            name=item["name"],
            image_url=item.get("image_url"),
            platform=item.get("platform", "MockStore"),
            category=item.get("category"),
            brand=item.get("brand"),
            current_price=price,
            original_price=float(item.get("original_price", price)),
            sold_count=sale_sold,
            sale_quantity=sale_qty,
            sale_sold=sale_sold,
            sale_start_at=_parse_iso_dt(item.get("sale_start_at")),
            sale_end_at=_parse_iso_dt(item.get("sale_end_at")),
            created_at=now,
            updated_at=now,
        )
        product.price_histories.append(
            PriceHistory(
                price=price,
                recorded_at=now,
                note="Đồng bộ từ MockStore (:5001)",
            )
        )
        db_session.add(product)
        existing_urls.add(url)
        added += 1

    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise
    logger.info("Đã đồng bộ %s sản phẩm mới từ MockStore (:5001).", added)
    return added, None


def sync_single_mock_product(
    product: Product,
    mail_config: Optional[dict] = None,
    timeout: int = 3,
) -> bool:
    """Đồng bộ tức thì 1 sản phẩm từ MockStore API để cập nhật giá & số suất sale mới nhất."""
    import re

    match = re.search(r"/product/(\d+)", product.url or "")
    if not match:
        return False
    mock_id = match.group(1)
    base_url = get_mock_store_url()
    if not base_url:
        return False
    try:
        resp = requests.get(f"{base_url}/api/products/{mock_id}", timeout=timeout)
        if resp.status_code != 200:
            return False
        item = resp.json()
    except requests.RequestException:
        return False

    new_price = float(item.get("current_price") or 0)
    if new_price <= 0:
        return False

    orig_price = float(item.get("original_price") or new_price)
    sale_qty = item.get("sale_quantity")
    sale_sold = int(item.get("sale_sold", 0)) if sale_qty is not None else None
    sale_start = _parse_iso_dt(item.get("sale_start_at"))
    sale_end = _parse_iso_dt(item.get("sale_end_at"))
    old_price = product.current_price
    price_changed = abs(old_price - new_price) >= 1
    sale_changed = (
        product.original_price != orig_price
        or product.sale_quantity != sale_qty
        or product.sale_sold != sale_sold
        or _as_utc(product.sale_start_at) != sale_start
        or _as_utc(product.sale_end_at) != sale_end
    )
    if not price_changed and not sale_changed:
        return False

    now = datetime.now(timezone.utc)
    product.original_price = orig_price
    product.sold_count = sale_sold
    product.sale_quantity = sale_qty
    product.sale_sold = sale_sold
    product.sale_start_at = sale_start
    product.sale_end_at = sale_end
    product.updated_at = now
    if price_changed:
        product.current_price = new_price
        note = (
            f"Flash Sale MockStore — SL: {sale_qty} suất"
            if new_price < old_price and sale_qty
            else ("Giảm giá từ MockStore" if new_price < old_price else "Khôi phục giá MockStore")
        )
        db_session.add(PriceHistory(product_id=product.id, price=new_price, recorded_at=now, note=note))
    db_session.commit()
    if price_changed and new_price < old_price:
        evaluate_alerts_for_product(product, mail_config=mail_config)
    return True
