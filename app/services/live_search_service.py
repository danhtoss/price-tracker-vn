from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import os
import re
import time
import requests
from bs4 import BeautifulSoup

from app.crawlers import CrawlerError, ProductData, get_price
from app.crawlers.base import BaseCrawler
from app.models import db_session
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.services.recommendation_service import infer_category_and_brand, is_accessory_name
from app.utils.logger import get_logger
from app.utils.text_utils import matches_vi_query, normalize_vi

logger = get_logger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}
_CACHE_TTL_SECONDS = 300
_RECENT_LIVE_QUERIES: dict[str, tuple[float, dict]] = {}

_TIKI_CATEGORY_IDS = {
    "Laptop": 8095,
    "Điện thoại": 1795,
    "Tai nghe": 1811,
    "Máy tính bảng": 1794,
    "Đồng hồ thông minh": 2657,
    "Tivi": 5015,
}
_MIN_PRICE_BY_CATEGORY = {
    "Laptop": 3_000_000.0,
    "Điện thoại": 1_500_000.0,
    "Máy tính bảng": 1_500_000.0,
    "Đồng hồ thông minh": 300_000.0,
    "Tai nghe": 80_000.0,
    "Tivi": 2_500_000.0,
}


def _filter_price_outliers(items: list[ProductData]) -> list[ProductData]:
    """Lọc bỏ phụ kiện giá quá rẻ so với nhóm kết quả liên quan nhất (chạy trước khi sort theo giá)."""
    if len(items) < 4:
        return items
    sample_prices = sorted(it.price for it in items[:10] if it.price > 0)
    if not sample_prices:
        return items
    ref_median = sample_prices[len(sample_prices) // 2]
    if ref_median < 1_000_000:
        return items
    floor_price = ref_median * 0.20
    filtered = [it for it in items if it.price >= floor_price]
    return filtered or items


def _resolve_target_category(query: str, explicit_category: str = "") -> str:
    if explicit_category:
        return explicit_category
    inferred_cat, _ = infer_category_and_brand(query)
    if inferred_cat and inferred_cat != "Phụ kiện":
        return inferred_cat
    return ""


def _is_valid_result(name: str, price: float, target_category: str, query: str = "") -> bool:
    if not is_accessory_name(query) and is_accessory_name(name):
        return False
    if not target_category or target_category == "Phụ kiện":
        return True
    min_price = _MIN_PRICE_BY_CATEGORY.get(target_category, 0.0)
    return price >= min_price


def _matches_query_slug(text: str, query_tokens: list[str]) -> bool:
    norm = normalize_vi(text)
    if not query_tokens:
        return True
    # Yêu cầu khớp toàn bộ token nếu query ngắn (<= 2 từ như "iphone 16"), tránh kéo nhầm iPhone 18
    if len(query_tokens) <= 2:
        return all(tok in norm for tok in query_tokens)
    return any(tok in norm for tok in query_tokens)


def _search_tiki(query: str, limit: int = 5, category: str = "") -> list[ProductData]:
    results: list[ProductData] = []
    target_cat = _resolve_target_category(query, category)
    params: dict = {"limit": max(limit * 6, 30), "q": query}
    if target_cat in _TIKI_CATEGORY_IDS:
        params["category"] = _TIKI_CATEGORY_IDS[target_cat]
    try:
        resp = requests.get(
            "https://tiki.vn/api/v2/products",
            params=params,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=6,
        )
        if resp.status_code != 200:
            return results
        for item in resp.json().get("data", []):
            name = (item.get("name") or "").strip()
            price = float(item.get("price") or 0)
            url_path = item.get("url_path") or ""
            if not name or price <= 0 or not url_path:
                continue
            if not matches_vi_query(f"{name} {url_path}", query):
                continue
            if not _is_valid_result(name, price, target_cat, query=query):
                continue
            sold_raw = item.get("quantity_sold")
            if isinstance(sold_raw, dict):
                sold_raw = sold_raw.get("value")
            orig_raw = item.get("original_price") or item.get("list_price")
            results.append(
                ProductData(
                    name=name,
                    price=price,
                    image_url=item.get("thumbnail_url"),
                    platform="Tiki",
                    url=f"https://tiki.vn/{url_path.split('?')[0].lstrip('/')}",
                    category=target_cat or None,
                    original_price=float(orig_raw) if orig_raw and float(orig_raw) > 0 else None,
                    sold_count=int(sold_raw) if isinstance(sold_raw, (int, float)) else None,
                )
            )
    except Exception as exc:
        logger.debug("Live search Tiki lỗi: %s", exc)
    results = _filter_price_outliers(results)
    results.sort(key=lambda x: x.price)
    return results[:limit]


def _crawl_urls_parallel(urls: list[str], limit: int = 5) -> list[ProductData]:
    items: list[ProductData] = []
    if not urls:
        return items
    with ThreadPoolExecutor(max_workers=min(12, len(urls))) as pool:
        futures = {pool.submit(get_price, u): u for u in urls}
        try:
            for fut in as_completed(futures, timeout=14):
                try:
                    items.append(fut.result())
                except (CrawlerError, Exception):
                    continue
        except TimeoutError:
            logger.warning("Hết thời gian chờ quét một số URL (%s/%s đã xong).", len(items), len(urls))
    items.sort(key=lambda x: x.price)
    return items[:limit]


def _search_cellphones(query: str, limit: int = 5) -> list[ProductData]:
    tokens = [t for t in normalize_vi(query).split() if len(t) >= 2]
    pool_size = max(limit * 2, 10)
    urls: list[str] = []
    try:
        resp = requests.get(
            "https://cellphones.com.vn/catalogsearch/result",
            params={"q": query},
            headers=_HEADERS,
            timeout=8,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"].split("?")[0]
            if href.endswith(".html") and href.startswith("/") and href.count("/") == 1:
                if _matches_query_slug(href + " " + a.get_text(" ", strip=True), tokens):
                    full = f"https://cellphones.com.vn{href}"
                    if full not in urls:
                        urls.append(full)
                        if len(urls) >= pool_size:
                            break
    except Exception as exc:
        logger.debug("Live search CellphoneS lỗi: %s", exc)
    return _crawl_urls_parallel(urls, limit=limit)


def _search_fptshop(query: str, limit: int = 5) -> list[ProductData]:
    target_cat = _resolve_target_category(query)
    # Ưu tiên gọi JSON search API (1 request nhanh, không cần crawl từng trang HTML)
    try:
        resp = requests.post(
            "https://papi.fptshop.com.vn/gw/v1/public/fulltext-search-service/search",
            json={
                "keyword": query,
                "pipeline": "Normal",
                "skipCount": 0,
                "maxResultCount": max(limit * 4, 20),
            },
            headers={
                **_HEADERS,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": "https://fptshop.com.vn",
                "Referer": "https://fptshop.com.vn/",
            },
            timeout=8,
        )
        if resp.status_code == 200:
            results: list[ProductData] = []
            for item in resp.json().get("items", []):
                name = (item.get("displayName") or item.get("name") or "").strip()
                slug = (item.get("slug") or "").lstrip("/")
                price = float(item.get("currentPrice") or item.get("price") or 0)
                if not name or not slug or price <= 0:
                    continue
                if not matches_vi_query(f"{name} {slug}", query):
                    continue
                if not _is_valid_result(name, price, target_cat, query=query):
                    continue
                orig_raw = float(item.get("originalPrice") or 0)
                orig_price = orig_raw if orig_raw > price else None
                img_obj = item.get("image")
                image_url = img_obj.get("src") if isinstance(img_obj, dict) else None
                sold_obj = item.get("sold")
                sold_raw = sold_obj.get("totalQuantity") if isinstance(sold_obj, dict) else None
                sold_count = int(sold_raw) if isinstance(sold_raw, (int, float)) and sold_raw > 0 else None
                results.append(
                    ProductData(
                        name=name,
                        price=price,
                        image_url=image_url,
                        platform="FPT Shop",
                        url=f"https://fptshop.com.vn/{slug}",
                        category=target_cat or None,
                        original_price=orig_price,
                        sold_count=sold_count,
                    )
                )
            if results:
                results = _filter_price_outliers(results)
                results.sort(key=lambda x: x.price)
                return results[:limit]
    except Exception as exc:
        logger.debug("Live search FPT Shop API lỗi: %s", exc)

    tokens = [t for t in normalize_vi(query).split() if len(t) >= 2]
    pool_size = max(limit * 2, 10)
    urls: list[str] = []
    pattern = re.compile(
        r"^/(dien-thoai|may-tinh-xach-tay|laptop|may-tinh-bang|tai-nghe|dong-ho-thong-minh|tivi)/[a-z0-9-]+$"
    )
    try:
        resp = requests.get(
            "https://fptshop.com.vn/tim-kiem",
            params={"s": query},
            headers=_HEADERS,
            timeout=8,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"].split("?")[0]
            candidate = href + " " + a.get_text(" ", strip=True)
            if pattern.match(href) and (matches_vi_query(candidate, query) or _matches_query_slug(candidate, tokens)):
                full = f"https://fptshop.com.vn{href}"
                if full not in urls:
                    urls.append(full)
                    if len(urls) >= pool_size:
                        break
    except Exception as exc:
        logger.debug("Live search FPT Shop HTML fallback lỗi: %s", exc)
    return _crawl_urls_parallel(urls, limit=limit)


def _fetch_mwg_cards(
    base_origin: str,
    platform_name: str,
    query: str,
    target_cat: str,
    tokens: list[str],
    limit: int,
) -> tuple[list[ProductData], list[str]]:
    pool_size = max(limit * 2, 10)
    urls: list[str] = []
    grouped_anchors: dict[str, list] = {}
    pattern = re.compile(r"^/(dtdd|laptop|may-tinh-bang|tai-nghe|dong-ho-thong-minh|tivi)/[a-z0-9-]+$")
    price_re = re.compile(r"(\d{1,3}(?:[.,]\d{3})+)\s*[đ₫]")
    sold_re = re.compile(r"Đã\s*bán\s*([\d.,]+\s*(?:tr|k)?)", re.IGNORECASE)
    resp = requests.get(
        f"{base_origin}/tim-kiem",
        params={"key": query},
        headers=_HEADERS,
        timeout=8,
    )
    if resp.status_code != 200:
        return [], []
    soup = BeautifulSoup(resp.text, "lxml")
    for a in soup.find_all("a", href=True):
        href = a["href"].split("?")[0]
        if not pattern.match(href):
            continue
        grouped_anchors.setdefault(href, []).append(a)
        candidate = href + " " + a.get_text(" ", strip=True)
        if matches_vi_query(candidate, query) or _matches_query_slug(candidate, tokens):
            full = f"{base_origin}{href}"
            if full not in urls and len(urls) < pool_size:
                urls.append(full)

    # Parse trực tiếp thẻ sản phẩm từ HTML kết quả tìm kiếm (1 request thay vì crawl từng trang)
    direct_cards: list[ProductData] = []
    for href, anchors in grouped_anchors.items():
        name = ""
        image_url = None
        orig_price = None
        price = 0.0
        sold_count = None
        for a in anchors:
            if not name and a.get("title"):
                name = a["title"].strip()
            for img in a.find_all("img"):
                alt = (img.get("alt") or "").strip()
                if alt:
                    if not name:
                        name = alt
                    if not image_url:
                        image_url = img.get("data-src") or img.get("src")
            del_tag = a.find("del")
            if del_tag and orig_price is None:
                parsed_orig = BaseCrawler.parse_vnd_price(del_tag.get_text(" ", strip=True))
                if parsed_orig > 0:
                    orig_price = parsed_orig
            a_text = a.get_text(" ", strip=True)
            if sold_count is None:
                m_sold = sold_re.search(a_text)
                if m_sold:
                    sold_count = BaseCrawler.parse_sold_count(m_sold.group(1))
            if price <= 0 and not del_tag:
                m_price = price_re.search(a_text)
                if m_price:
                    parsed_price = BaseCrawler.parse_vnd_price(m_price.group(0))
                    if parsed_price > 0:
                        price = parsed_price
        if not name or price <= 0:
            continue
        if not (matches_vi_query(f"{href} {name}", query) or _matches_query_slug(f"{href} {name}", tokens)):
            continue
        if not _is_valid_result(name, price, target_cat, query=query):
            continue
        direct_cards.append(
            ProductData(
                name=name,
                price=price,
                image_url=image_url,
                platform=platform_name,
                url=f"{base_origin}{href}",
                category=target_cat or None,
                original_price=orig_price if orig_price and orig_price > price else None,
                sold_count=sold_count,
            )
        )
    if direct_cards:
        direct_cards = _filter_price_outliers(direct_cards)
        direct_cards.sort(key=lambda x: x.price)
        return direct_cards[:limit], urls
    return [], urls


def _search_tgdd(query: str, limit: int = 5) -> list[ProductData]:
    target_cat = _resolve_target_category(query)
    tokens = [t for t in normalize_vi(query).split() if len(t) >= 2]
    # Tivi nằm trên Điện Máy Xanh (cùng hệ thống MWG với TGDĐ)
    if target_cat == "Tivi":
        sources = (
            ("https://www.dienmayxanh.com", "Điện Máy Xanh"),
            ("https://www.thegioididong.com", "Thế Giới Di Động"),
        )
    else:
        sources = (
            ("https://www.thegioididong.com", "Thế Giới Di Động"),
            ("https://www.dienmayxanh.com", "Điện Máy Xanh"),
        )

    fallback_urls: list[str] = []
    for base_origin, platform_name in sources:
        try:
            cards, urls = _fetch_mwg_cards(base_origin, platform_name, query, target_cat, tokens, limit)
            if cards:
                return cards
            if not fallback_urls and urls:
                fallback_urls = urls
        except Exception as exc:
            logger.debug("Live search %s lỗi: %s", platform_name, exc)
    return _crawl_urls_parallel(fallback_urls, limit=limit)


def live_search_with_report(
    query: str,
    max_per_platform: int = 5,
    force_refresh: bool = False,
    category: str = "",
) -> tuple[int, dict]:
    """
    Quét trực tiếp sản phẩm thật trên Tiki, CellphoneS, FPT Shop, TGDĐ theo từ khóa,
    lưu/cập nhật vào CSDL và trả về (số SP lưu, báo cáo từng sàn).
    """
    norm_q = normalize_vi(query)
    if len(norm_q) < 2:
        return 0, {}

    target_cat = _resolve_target_category(query, category)
    cache_key = f"{norm_q}|{target_cat}"
    now_ts = time.time()
    cached = _RECENT_LIVE_QUERIES.get(cache_key)
    if not force_refresh and cached and (now_ts - cached[0] < _CACHE_TTL_SECONDS):
        return 0, {**cached[1], "from_cache": True}

    def _call_tiki(q: str, limit: int):
        try:
            return _search_tiki(q, limit=limit, category=target_cat)
        except TypeError:
            return _search_tiki(q, limit)

    found_items: list[ProductData] = []
    platform_searchers = {
        "Tiki": _call_tiki,
        "CellphoneS": _search_cellphones,
        "FPT Shop": _search_fptshop,
        "Thế Giới Di Động": _search_tgdd,
    }
    platform_counts = {name: 0 for name in platform_searchers}
    is_vercel = bool(os.getenv("VERCEL"))
    # Trên Vercel, FPT/TGDĐ/CellphoneS bị WAF chặn IP cloud gây treo 15s; chỉ quét Tiki live (dữ liệu 3 sàn kia lấy từ kho Postgres)
    active_searchers = {"Tiki": _call_tiki} if is_vercel else platform_searchers
    wait_timeout = 5 if is_vercel else 15

    with ThreadPoolExecutor(max_workers=len(active_searchers)) as pool:
        futures = {
            pool.submit(fn, query, max_per_platform): name
            for name, fn in active_searchers.items()
        }
        try:
            for fut in as_completed(futures, timeout=wait_timeout):
                pname = futures[fut]
                try:
                    items = [
                        it
                        for it in fut.result()
                        if matches_vi_query(f"{it.name} {it.url}", query)
                        and _is_valid_result(it.name, it.price, target_cat, query=query)
                    ]
                    platform_counts[pname] = len(items)
                    found_items.extend(items)
                except Exception:
                    continue
        except TimeoutError:
            logger.warning("Quét trực tiếp từ khóa '%s' quá %s giây, trả về kết quả đã thu được.", query, wait_timeout)

    report = {"platforms": platform_counts, "total_found": len(found_items), "from_cache": False}
    if found_items:
        _RECENT_LIVE_QUERIES[cache_key] = (now_ts, report)

    if not found_items:
        return 0, report

    now = datetime.now(timezone.utc)
    saved_count = 0
    for data in found_items:
        cat, brand = infer_category_and_brand(data.name)
        existing = db_session.query(Product).filter_by(url=data.url).first()
        if existing:
            if abs(existing.current_price - data.price) >= 1:
                existing.current_price = data.price
                existing.updated_at = now
                db_session.add(
                    PriceHistory(
                        product_id=existing.id,
                        price=data.price,
                        recorded_at=now,
                        note="Quét tìm kiếm trực tiếp",
                    )
                )
            existing.image_url = data.image_url or existing.image_url
            existing.category = existing.category or data.category or cat
            existing.brand = existing.brand or data.brand or brand
            if data.original_price is not None:
                existing.original_price = data.original_price
            if data.sold_count is not None:
                existing.sold_count = data.sold_count
        else:
            p = Product(
                url=data.url,
                name=data.name,
                image_url=data.image_url,
                platform=data.platform,
                category=data.category or cat,
                brand=data.brand or brand,
                current_price=data.price,
                original_price=data.original_price,
                sold_count=data.sold_count,
                created_at=now,
                updated_at=now,
            )
            db_session.add(p)
            db_session.flush()
            db_session.add(
                PriceHistory(
                    product_id=p.id,
                    price=data.price,
                    recorded_at=now,
                    note="Tìm kiếm trực tiếp từ sàn",
                )
            )
        saved_count += 1

    db_session.commit()
    logger.info("Live search '%s': đã quét và lưu %s sản phẩm thật.", query, saved_count)
    return saved_count, report


def live_search_and_save(
    query: str, max_per_platform: int = 5, force_refresh: bool = False
) -> int:
    """Hàm rút gọn trả về số sản phẩm thật đã quét và lưu."""
    saved_count, _ = live_search_with_report(
        query, max_per_platform=max_per_platform, force_refresh=force_refresh
    )
    return saved_count
