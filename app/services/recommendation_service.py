import re
from typing import Optional

from app.models import db_session
from app.models.product import Product
from app.utils.text_utils import normalize_vi

_CATEGORY_KEYWORDS = {
    "Máy tính bảng": ("may tinh bang", "ipad", "tablet", "tab s", "galaxy tab", "redmi pad", "xiaomi pad"),
    "Laptop": (
        "may tinh xach tay",
        "macbook",
        "laptop",
        "thinkpad",
        "vivobook",
        "inspiron",
        "zenbook",
        "legion",
        "ideapad",
        "zephyrus",
        "omnibook",
        "prestige",
        "victus",
        "aspire",
        "rimbook",
        "gaming a16",
        "asus tuf",
        "tuf gaming",
        "rog strix",
        "rog flow",
        "acer nitro",
        "predator",
        "lenovo loq",
        "msi katana",
        "dell xps",
        "latitude",
        "pavilion",
        "probook",
        "elitebook",
    ),
    "Điện thoại": ("dien thoai", "iphone", "galaxy", "phone", "redmi", "xiaomi", "oppo", "pixel", "spark", "izi", "tecno", "masstel"),
    "Tai nghe": ("tai nghe", "headphone", "airpods", "wh-1000", "earbuds", "buds"),
    "Đồng hồ thông minh": ("dong ho", "watch", "band", "garmin", "forerunner"),
    "Tivi": ("tivi", "smart tv"),
}

_BRAND_KEYWORDS = (
    "Apple",
    "Samsung",
    "Sony",
    "Xiaomi",
    "Asus",
    "Dell",
    "Lenovo",
    "HP",
    "LG",
    "JBL",
    "Oppo",
    "Logitech",
    "Garmin",
    "MSI",
    "Acer",
    "Gigabyte",
    "Huawei",
    "Colorful",
    "Tecno",
    "Masstel",
    "AVA+",
    "Kidcare",
)

_ACCESSORY_KEYWORDS = (
    "kep giu",
    "day cap",
    "cap sac",
    "cap mang",
    "day mang",
    "den led",
    "bo dung cu",
    "ve sinh",
    "op lung",
    "cuong luc",
    "mieng dan",
    "tui chong soc",
    "gia do",
    "de tan nhiet",
    "balo",
    "lot chuot",
    "sac du phong",
    "cu sac",
    "hub usb",
    "dau chuyen",
    "adapter",
    "vo bao",
    "bao da",
    "ban phim roi",
    "keo tu dinh",
    "phu kien",
    "dan man hinh",
    "sac danh cho",
    "sac laptop",
    "sac cho laptop",
    "bo sac",
    "day sac",
    "dieu khien",
    "remote",
    "gia treo",
    "khung treo",
    "chan de",
    "chuot bay",
    "vo boc",
    "bao silicon",
    "day nguon",
    "cap hdmi",
    "day hdmi",
    "tv box",
    "de sac",
    "dock sac",
    "day deo",
    "pin sac",
    "bo thu phat",
    "ang ten",
    "anten",
    "khay sim",
    "ngoi but",
    "tui dung",
    "hop dung",
    "kinh cuong luc",
    "mieng lot",
    "bao case",
    "op case",
    "case cho",
    "nut tai nghe",
    "dem tai",
    "lanyard",
    "boc tai nghe",
    "day deo tai nghe",
    "hop sac thay the",
)

_STOPWORDS = {"chinh", "hang", "inch", "pro", "max", "plus", "mini", "the", "and", "cho", "voi"}


def is_accessory_name(name: str) -> bool:
    """Nhận diện phụ kiện giá rẻ dễ chứa từ khóa 'laptop'/'điện thoại' trong tiêu đề."""
    norm = normalize_vi(name)
    return any(kw in norm for kw in _ACCESSORY_KEYWORDS)


def infer_category_and_brand(name: str) -> tuple[Optional[str], Optional[str]]:
    """Suy luận danh mục và hãng sản xuất từ tên sản phẩm (hỗ trợ cả tiếng Việt không dấu)."""
    norm = normalize_vi(name)
    category = None
    if is_accessory_name(name):
        category = "Phụ kiện"
    else:
        for cat, kws in _CATEGORY_KEYWORDS.items():
            if any(kw in norm for kw in kws):
                category = cat
                break

    brand = None
    for b in _BRAND_KEYWORDS:
        if normalize_vi(b) in norm:
            brand = b
            break
    if brand is None and any(
        kw in norm for kw in ("iphone", "macbook", "ipad", "airpods", "apple watch")
    ):
        brand = "Apple"

    return category, brand


def _tokenize_name(name: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]+", normalize_vi(name)))
    return {t for t in tokens if len(t) >= 2 and t not in _STOPWORDS}


def recommend_for_product(target: Product, limit: int = 4) -> list[dict]:
    """
    Chấm điểm và gợi ý sản phẩm tương tự cho một sản phẩm đang xem:
    - Cùng danh mục (+30), cùng hãng (+25), trùng từ khóa tên (+8/từ, tối đa +32)
    - Tầm giá ±25% (+20)
    - Rẻ hơn ở cửa hàng khác (+35)
    """
    candidates = db_session.query(Product).filter(Product.id != target.id).all()
    if not candidates:
        return []

    target_cat = target.category or infer_category_and_brand(target.name)[0]
    target_brand = target.brand or infer_category_and_brand(target.name)[1]
    target_tokens = _tokenize_name(target.name)
    target_price = target.current_price or 0.0

    scored: list[dict] = []
    for p in candidates:
        score = 0
        reasons: list[str] = []

        p_cat = p.category or infer_category_and_brand(p.name)[0]
        p_brand = p.brand or infer_category_and_brand(p.name)[1]

        if target_cat and p_cat != target_cat:
            continue

        if target_cat and p_cat and target_cat == p_cat:
            score += 30
            reasons.append(f"Cùng danh mục {p_cat}")

        if target_brand and p_brand and target_brand.lower() == p_brand.lower():
            score += 25
            reasons.append(f"Cùng hãng {p_brand}")

        overlap = target_tokens & _tokenize_name(p.name)
        if overlap:
            name_pts = min(32, len(overlap) * 8)
            score += name_pts
            reasons.append("Tên tương đồng")

        if target_price > 0 and p.current_price > 0:
            ratio = abs(p.current_price - target_price) / target_price
            if ratio <= 0.25:
                score += 20
                reasons.append("Cùng tầm giá (±25%)")
            in_price_range = ratio <= 0.35
            price_dist = abs(p.current_price - target_price)
        else:
            in_price_range = True
            price_dist = p.current_price

        brand_match = (not target_brand) or bool(
            p_brand and p_brand.lower() == target_brand.lower()
        )
        cat_match = (not target_cat) or bool(p_cat and target_cat == p_cat)

        savings = 0.0
        if (
            target_price > 0
            and 0 < p.current_price < target_price
            and p.platform != target.platform
            and (len(overlap) >= 2 or (target_cat == p_cat and target_brand == p_brand))
        ):
            score += 35
            savings = target_price - p.current_price
            reasons.insert(0, f"Rẻ hơn ở {p.platform}")

        if score > 0:
            scored.append(
                {
                    "product": p,
                    "score": score,
                    "reasons": reasons[:3],
                    "savings": savings,
                    "cat_match": cat_match,
                    "brand_match": brand_match,
                    "in_price_range": in_price_range,
                    "price_dist": price_dist,
                }
            )

    scored.sort(
        key=lambda item: (
            not item["cat_match"],
            not item["brand_match"],
            not item["in_price_range"],
            -item["score"],
            item["price_dist"],
        )
    )
    return scored[:limit]


def recommend_for_preferences(
    categories: list[str] | None = None,
    platforms: list[str] | None = None,
    keyword: str = "",
    limit: int = 4,
    include_mock: bool = True,
    reference_price: Optional[float] = None,
    exclude_ids: set[int] | None = None,
) -> list[Product]:
    """Gợi ý sản phẩm nổi bật theo sở thích, ưu tiên đúng danh mục, đúng hãng và trong tầm giá (±35%)."""
    categories = [c for c in (categories or []) if c]
    if not categories and keyword:
        kw_cat = infer_category_and_brand(keyword)[0]
        if kw_cat:
            categories = [kw_cat]
    platforms = [p for p in (platforms or []) if p]
    kw_tokens = _tokenize_name(keyword)
    target_brand = infer_category_and_brand(keyword)[1] if keyword else None
    excluded = exclude_ids or set()

    all_products = db_session.query(Product).all()
    if not include_mock:
        all_products = [p for p in all_products if is_real_product(p)]
    if excluded:
        all_products = [p for p in all_products if p.id not in excluded]
    if not is_accessory_name(keyword) and "Phụ kiện" not in categories:
        all_products = [
            p for p in all_products if not is_accessory_name(p.name) and p.category != "Phụ kiện"
        ]
    if not all_products:
        return []

    scored: list[tuple] = []
    for p in all_products:
        score = 0
        inferred_cat, inferred_brand = infer_category_and_brand(p.name)
        p_cat = p.category or inferred_cat
        p_brand = p.brand or inferred_brand

        if categories and p_cat not in categories:
            continue

        brand_match = (not target_brand) or bool(
            p_brand and p_brand.lower() == target_brand.lower()
        )
        if target_brand and brand_match:
            score += 50

        if reference_price and reference_price > 0 and p.current_price > 0:
            ratio = abs(p.current_price - reference_price) / reference_price
            in_price_range = ratio <= 0.35
            price_dist = abs(p.current_price - reference_price)
            if in_price_range:
                score += 40
        else:
            in_price_range = True
            price_dist = p.current_price

        cat_match = (not categories) or bool(p_cat and p_cat in categories)
        if categories and p_cat in categories:
            score += 40
        if platforms and p.platform in platforms:
            score += 25
        if kw_tokens:
            overlap = kw_tokens & _tokenize_name(p.name)
            score += len(overlap) * 15

        if score > 0 or (not categories and not platforms and not kw_tokens):
            scored.append(
                (
                    not cat_match,
                    not brand_match,
                    not in_price_range,
                    not is_real_product(p),
                    -score,
                    price_dist,
                    p,
                )
            )

    scored.sort(key=lambda x: x[:6])
    return [item[6] for item in scored[:limit]]


MOCK_STORE_PLATFORMS = {"TechZone", "MegaMart", "DigiStore", "SmartBuy", "VNShop"}


def is_real_product(product: Product) -> bool:
    """Phân biệt sản phẩm từ sàn thật với sản phẩm giả lập MockStore (local :5001 hoặc domain riêng)."""
    if (product.platform or "") in MOCK_STORE_PLATFORMS:
        return False
    url = product.url or ""
    return not (url.startswith("http://127.0.0.1:5001") or url.startswith("/mock-store/"))


def build_price_comparison(products: list[Product]) -> list[dict]:
    """
    Gom nhóm các sản phẩm trên nhiều nền tảng để so sánh giá từ rẻ nhất đến đắt nhất.
    Ưu tiên hiển thị nhóm sản phẩm thật (Tiki, TGDĐ, CellphoneS, FPT Shop, Shopee) lên trước MockStore.
    """
    if not products:
        return []

    real_products = [p for p in products if is_real_product(p)]
    groups_map: dict[str, list[Product]] = {}
    for p in products:
        key = normalize_vi(p.name)
        groups_map.setdefault(key, []).append(p)

    multi_platform_groups: list[dict] = []
    for _, items in groups_map.items():
        distinct_platforms = {p.platform for p in items}
        if len(distinct_platforms) >= 2:
            sorted_items = sorted(items, key=lambda x: x.current_price)
            min_p = sorted_items[0].current_price
            max_p = sorted_items[-1].current_price
            has_real = any(is_real_product(x) for x in sorted_items)
            multi_platform_groups.append(
                {
                    "title": sorted_items[0].name,
                    "category": sorted_items[0].category,
                    "offers": sorted_items,
                    "best_platform": sorted_items[0].platform,
                    "min_price": min_p,
                    "max_price": max_p,
                    "savings": max(0.0, max_p - min_p),
                    "has_real": has_real,
                }
            )

    # Nếu có sản phẩm thật khớp tìm kiếm nhưng tên khác nhau giữa các sàn, tạo 1 nhóm so sánh riêng cho sàn thật ở đầu
    real_comparison: list[dict] = []
    if real_products and not any(g["has_real"] for g in multi_platform_groups):
        sorted_real = sorted(real_products, key=lambda x: x.current_price)
        chosen_real: list[Product] = []
        chosen_ids: set[int] = set()
        seen_platforms: set[str] = set()
        # Ưu tiên lấy ít nhất 1 SP rẻ nhất từ MỖI nền tảng thật trước khi lấp đầy 10 dòng
        for p in sorted_real:
            if p.platform not in seen_platforms:
                chosen_real.append(p)
                chosen_ids.add(id(p))
                seen_platforms.add(p.platform)
                if len(chosen_real) >= 10:
                    break
        if len(chosen_real) < 10:
            for p in sorted_real:
                if id(p) not in chosen_ids:
                    chosen_real.append(p)
                    chosen_ids.add(id(p))
                    if len(chosen_real) >= 10:
                        break
        displayed_real = sorted(chosen_real, key=lambda x: x.current_price)
        min_p = displayed_real[0].current_price
        max_p = displayed_real[-1].current_price
        real_comparison.append(
            {
                "title": "Sản phẩm thật trên các sàn (xếp từ rẻ đến đắt)",
                "category": None,
                "offers": displayed_real,
                "best_platform": displayed_real[0].platform,
                "min_price": min_p,
                "max_price": max_p,
                "savings": max(0.0, max_p - min_p),
                "has_real": True,
            }
        )

    if multi_platform_groups:
        multi_platform_groups.sort(key=lambda g: (not g["has_real"], -g["savings"], g["min_price"]))
        return real_comparison + multi_platform_groups

    if real_comparison:
        return real_comparison

    displayed_all = sorted(products, key=lambda x: (not is_real_product(x), x.current_price))[:10]
    min_p = min(x.current_price for x in displayed_all)
    max_p = max(x.current_price for x in displayed_all)
    return [
        {
            "title": "So sánh giá các sản phẩm phù hợp trên mọi nền tảng",
            "category": None,
            "offers": displayed_all,
            "best_platform": displayed_all[0].platform,
            "min_price": min_p,
            "max_price": max_p,
            "savings": max(0.0, max_p - min_p),
            "has_real": bool(real_products),
        }
    ]

