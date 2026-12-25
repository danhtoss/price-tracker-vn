from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import random
from threading import Lock
from typing import Optional

from app.utils.text_utils import normalize_vi

CATEGORIES = [
    ("Điện thoại", 18000000, ("Apple", "Samsung", "Xiaomi", "Oppo")),
    ("Laptop", 22000000, ("Apple", "Dell", "Asus", "Lenovo")),
    ("Tai nghe", 3500000, ("Sony", "Apple", "Samsung", "JBL")),
    ("Máy tính bảng", 12000000, ("Apple", "Samsung", "Xiaomi", "Lenovo")),
    ("Đồng hồ thông minh", 6500000, ("Apple", "Samsung", "Xiaomi", "Garmin")),
]

MODELS_BY_CATEGORY = {
    "Điện thoại": ["Pro Max", "Ultra", "Plus", "Note", "Lite"],
    "Laptop": ["Air", "Pro", "Zen", "Think", "Slim"],
    "Tai nghe": ["WH-1000", "Buds Pro", "Studio", "Live", "Bass"],
    "Máy tính bảng": ["Pad Pro", "Tab S", "Pad Air", "MatePad", "Tab Lite"],
    "Đồng hồ thông minh": ["Watch Ultra", "Watch S", "Band Pro", "Forerunner", "Active"],
}

VARIANTS_BY_CATEGORY = {
    "Điện thoại": ("128GB", "256GB"),
    "Laptop": ("16GB/512GB", "32GB/1TB"),
    "Tai nghe": ("Bản Tiêu chuẩn", "Bản Chống ồn ANC"),
    "Máy tính bảng": ("WiFi 128GB", "5G 256GB"),
    "Đồng hồ thông minh": ("41mm", "45mm"),
}

STORES = ("TechZone", "MegaMart", "DigiStore", "SmartBuy", "VNShop")


@dataclass
class MockProduct:
    id: int
    name: str
    category: str
    brand: str
    model: str
    variant: str
    platform: str
    original_price: float
    current_price: float
    image_url: str
    url: str
    updated_at: str
    is_discounted: bool = False
    sale_quantity: Optional[int] = None
    sale_sold: int = 0
    sale_start_at: Optional[str] = None
    sale_end_at: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


class MockCatalog:
    """Kho 1.000 sản phẩm giả lập (5 danh mục x 4 hãng x 5 mẫu x 2 cấu hình x 5 cửa hàng)."""

    def __init__(self, base_url: str = "http://127.0.0.1:5001"):
        self.base_url = base_url.rstrip("/")
        self._lock = Lock()
        self.products: dict[int, MockProduct] = {}
        self._generate_catalog()

    def _generate_catalog(self) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        pid = 1
        for cat_idx, (category, base_price, brands) in enumerate(CATEGORIES):
            models = MODELS_BY_CATEGORY[category]
            variants = VARIANTS_BY_CATEGORY[category]
            for brand_idx, brand in enumerate(brands):
                for model_idx, model in enumerate(models):
                    for var_idx, variant in enumerate(variants):
                        for store_idx, store in enumerate(STORES):
                            # Tạo giá khác nhau nhẹ giữa cấu hình và giữa 5 cửa hàng
                            price = (
                                base_price
                                + brand_idx * 1200000
                                + model_idx * 800000
                                + var_idx * 2500000
                                + (store_idx - 2) * 350000
                            )
                            price = float(max(500000, round(price, -3)))
                            name = f"{brand} {model} {variant} ({category})"
                            self.products[pid] = MockProduct(
                                id=pid,
                                name=name,
                                category=category,
                                brand=brand,
                                model=model,
                                variant=variant,
                                platform=store,
                                original_price=price,
                                current_price=price,
                                image_url=f"{self.base_url}/svg/{pid}.svg",
                                url=f"{self.base_url}/product/{pid}",
                                updated_at=now_iso,
                                is_discounted=False,
                            )
                            pid += 1

    @staticmethod
    def _parse_iso(iso_str: Optional[str]) -> Optional[datetime]:
        if not iso_str:
            return None
        try:
            dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def _expire_if_ended(self, p: MockProduct, now: datetime) -> bool:
        """Tự khôi phục giá gốc nếu đợt sale đã hết hạn hoặc hết suất."""
        if not p.is_discounted:
            return False
        end_dt = self._parse_iso(p.sale_end_at)
        time_over = end_dt is not None and now >= end_dt
        sold_out = p.sale_quantity is not None and p.sale_sold >= p.sale_quantity
        if not (time_over or sold_out):
            return False
        with self._lock:
            if not p.is_discounted:
                return False
            p.current_price = p.original_price
            p.is_discounted = False
            p.sale_quantity = None
            p.sale_sold = 0
            p.sale_start_at = None
            p.sale_end_at = None
            p.updated_at = now.isoformat()
            return True

    def list_products(
        self,
        q: str = "",
        category: str = "",
        platform: str = "",
        page: int = 1,
        per_page: int = 24,
        only_discounted: bool = False,
    ) -> tuple[list[MockProduct], int]:
        now = datetime.now(timezone.utc)
        q_lower = (q or "").strip().lower()
        items = list(self.products.values())
        for p in items:
            if p.is_discounted:
                self._expire_if_ended(p, now)
        if only_discounted:
            items = [p for p in items if p.is_discounted]
        if category:
            items = [p for p in items if p.category == category]
        if platform:
            items = [p for p in items if p.platform == platform]
        if q_lower:
            norm_q = normalize_vi(q_lower)
            items = [
                p
                for p in items
                if norm_q in normalize_vi(f"{p.name} {p.brand} {p.category}")
            ]
        total = len(items)
        start = max(0, (page - 1) * per_page)
        return items[start : start + per_page], total

    def get(self, product_id: int) -> Optional[MockProduct]:
        p = self.products.get(product_id)
        if p and p.is_discounted:
            self._expire_if_ended(p, datetime.now(timezone.utc))
        return p

    def apply_discount(
        self,
        product_id: int,
        discount_percent: Optional[float] = None,
        new_price: Optional[float] = None,
        sale_quantity: Optional[int] = None,
        duration_minutes: Optional[int] = None,
    ) -> Optional[MockProduct]:
        with self._lock:
            p = self.products.get(product_id)
            if not p:
                return None
            if new_price is not None and new_price > 0:
                p.current_price = float(round(new_price, -3))
            else:
                pct = discount_percent if discount_percent and 0 < discount_percent < 100 else 20.0
                p.current_price = float(round(p.original_price * (1 - pct / 100.0), -3))
            now = datetime.now(timezone.utc)
            p.is_discounted = p.current_price < p.original_price
            if p.is_discounted:
                qty = int(sale_quantity) if sale_quantity and int(sale_quantity) > 0 else 20
                dur = int(duration_minutes) if duration_minutes and int(duration_minutes) > 0 else 30
                p.sale_quantity = qty
                p.sale_sold = 0
                p.sale_start_at = now.isoformat()
                p.sale_end_at = (now + timedelta(minutes=dur)).isoformat()
            else:
                p.sale_quantity = None
                p.sale_sold = 0
                p.sale_start_at = None
                p.sale_end_at = None
            p.updated_at = now.isoformat()
            return p

    def record_sale_purchase(self, product_id: int, qty: int = 1) -> Optional[MockProduct]:
        """Ghi nhận thêm lượt mua trong đợt sale; tự kết thúc sale khi hết suất."""
        now = datetime.now(timezone.utc)
        with self._lock:
            p = self.products.get(product_id)
            if not p or not p.is_discounted:
                return p
            if p.sale_quantity is not None:
                p.sale_sold = min(p.sale_quantity, p.sale_sold + max(1, int(qty)))
                if p.sale_sold >= p.sale_quantity:
                    p.current_price = p.original_price
                    p.is_discounted = False
                    p.sale_quantity = None
                    p.sale_sold = 0
                    p.sale_start_at = None
                    p.sale_end_at = None
            p.updated_at = now.isoformat()
            return p

    def restore_price(self, product_id: int) -> Optional[MockProduct]:
        with self._lock:
            p = self.products.get(product_id)
            if not p:
                return None
            p.current_price = p.original_price
            p.is_discounted = False
            p.sale_quantity = None
            p.sale_sold = 0
            p.sale_start_at = None
            p.sale_end_at = None
            p.updated_at = datetime.now(timezone.utc).isoformat()
            return p

    def count_discounted(self) -> int:
        now = datetime.now(timezone.utc)
        count = 0
        for p in self.products.values():
            if p.is_discounted and not self._expire_if_ended(p, now):
                count += 1
        return count

    def apply_random_flash_sale(
        self,
        count: int = 10,
        min_percent: int = 10,
        max_percent: int = 35,
        min_qty: int = 5,
        max_qty: int = 30,
        duration_minutes: int = 30,
    ) -> list[MockProduct]:
        """Chọn ngẫu nhiên nhiều sản phẩm và bật Flash Sale kèm SL & thời gian ngẫu nhiên."""
        now = datetime.now(timezone.utc)
        end_iso = (now + timedelta(minutes=max(1, int(duration_minutes)))).isoformat()
        start_iso = now.isoformat()
        with self._lock:
            pool_not_sale = [p for p in self.products.values() if not p.is_discounted]
            target_n = max(1, min(len(self.products), int(count)))
            if len(pool_not_sale) >= target_n:
                chosen = random.sample(pool_not_sale, target_n)
            else:
                chosen = list(pool_not_sale)
                remaining_pool = [p for p in self.products.values() if p.is_discounted]
                need = target_n - len(chosen)
                if remaining_pool and need > 0:
                    chosen.extend(random.sample(remaining_pool, min(need, len(remaining_pool))))

            lo_pct = max(5, min(80, int(min_percent)))
            hi_pct = max(lo_pct, min(90, int(max_percent)))
            lo_qty = max(1, int(min_qty))
            hi_qty = max(lo_qty, int(max_qty))

            for p in chosen:
                pct = random.randint(lo_pct, hi_pct)
                p.current_price = float(round(p.original_price * (1 - pct / 100.0), -3))
                p.is_discounted = p.current_price < p.original_price
                p.sale_quantity = random.randint(lo_qty, hi_qty)
                p.sale_sold = 0
                p.sale_start_at = start_iso
                p.sale_end_at = end_iso
                p.updated_at = start_iso
            return chosen

    def restore_all_discounts(self) -> int:
        """Khôi phục giá gốc cho toàn bộ sản phẩm đang sale."""
        now_iso = datetime.now(timezone.utc).isoformat()
        restored = 0
        with self._lock:
            for p in self.products.values():
                if p.is_discounted or p.sale_quantity is not None or p.sale_end_at is not None:
                    p.current_price = p.original_price
                    p.is_discounted = False
                    p.sale_quantity = None
                    p.sale_sold = 0
                    p.sale_start_at = None
                    p.sale_end_at = None
                    p.updated_at = now_iso
                    restored += 1
        return restored

    def get_changes(self, since_iso: Optional[str] = None) -> list[MockProduct]:
        now = datetime.now(timezone.utc)
        for p in self.products.values():
            if p.is_discounted:
                self._expire_if_ended(p, now)
        if not since_iso:
            return [p for p in self.products.values() if p.is_discounted]
        return [p for p in self.products.values() if p.updated_at > since_iso]
