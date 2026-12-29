import re
from typing import Optional
import requests

from app.crawlers.base import (
    BaseCrawler,
    NetworkOrBlockedError,
    ParseProductError,
    ProductData,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


class ShopeeCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu sản phẩm từ sàn thương mại điện tử Shopee."""

    PLATFORM_NAME = "Shopee"
    DOMAINS = ("shopee.vn",)
    API_URL = "https://shopee.vn/api/v4/item/get?itemid={item_id}&shopid={shop_id}"

    @staticmethod
    def extract_ids(url: str) -> tuple[Optional[str], Optional[str]]:
        """Trích xuất (shop_id, item_id) từ URL Shopee dạng -i.<shop_id>.<item_id> hoặc /product/<shop_id>/<item_id>."""
        match = re.search(r"-i\.(\d+)\.(\d+)", url)
        if match:
            return match.group(1), match.group(2)
        match = re.search(r"/product/(\d+)/(\d+)", url)
        if match:
            return match.group(1), match.group(2)
        return None, None

    def get_price(self, url: str) -> ProductData:
        shop_id, item_id = self.extract_ids(url)
        if shop_id and item_id:
            try:
                return self._fetch_via_api(shop_id, item_id, url)
            except (NetworkOrBlockedError, ParseProductError) as exc:
                logger.warning("Shopee API thất bại (%s), thử phân tích HTML.", exc)

        return self._fetch_via_html(url)

    def _fetch_via_api(self, shop_id: str, item_id: str, original_url: str) -> ProductData:
        api_endpoint = self.API_URL.format(shop_id=shop_id, item_id=item_id)
        try:
            resp = self.session.get(
                api_endpoint,
                headers={
                    "Accept": "application/json",
                    "Referer": original_url,
                },
                timeout=self.timeout,
            )
            if resp.status_code in (403, 418, 429, 503):
                raise NetworkOrBlockedError(f"Shopee API bị chặn (HTTP {resp.status_code}).")
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException as exc:
            raise NetworkOrBlockedError(f"Lỗi kết nối Shopee API: {exc}") from exc

        data = payload.get("data") or {}
        name = data.get("name")
        raw_price = data.get("price") or data.get("price_min")
        # Shopee API v4 lưu giá theo đơn vị 10^-5 VNĐ
        price = float(raw_price) / 100000.0 if isinstance(raw_price, (int, float)) and raw_price > 0 else None
        raw_orig = data.get("price_before_discount") or data.get("price_max_before_discount")
        original_price = (
            float(raw_orig) / 100000.0
            if isinstance(raw_orig, (int, float)) and raw_orig > 0
            else None
        )
        sold_count = self.parse_sold_count(data.get("historical_sold") or data.get("sold"))

        image_hash = data.get("image")
        image_url = f"https://down-vn.img.susercontent.com/file/{image_hash}" if image_hash else None

        if not name or price is None or price <= 0:
            raise ParseProductError("Không lấy được tên hoặc giá sản phẩm từ Shopee API.")

        return ProductData(
            name=str(name).strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=original_url,
            original_price=original_price,
            sold_count=sold_count,
        )

    def _fetch_via_html(self, url: str) -> ProductData:
        soup = self.fetch_html(url)
        ld = self.extract_json_ld(soup)

        name = ld.get("name") or self.extract_meta_content(
            soup, ("property", "og:title"), ("name", "title")
        )
        if not name and soup.find("h1"):
            name = soup.find("h1").get_text(strip=True)

        image_url = ld.get("image")
        if isinstance(image_url, list) and image_url:
            image_url = image_url[0]
        if isinstance(image_url, dict):
            image_url = image_url.get("url") or image_url.get("contentUrl")
        if not image_url:
            image_url = self.extract_meta_content(soup, ("property", "og:image"))

        offers = ld.get("offers", {}) if isinstance(ld.get("offers"), dict) else {}
        price = self.parse_vnd_price(offers.get("price"))
        if price is None:
            meta_price = self.extract_meta_content(soup, ("property", "product:price:amount"))
            price = self.parse_vnd_price(meta_price)

        if not name or price is None:
            raise ParseProductError(
                "Không thể trích xuất dữ liệu sản phẩm từ Shopee (trang yêu cầu JavaScript hoặc xác minh)."
            )

        return ProductData(
            name=name.strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=url,
        )
