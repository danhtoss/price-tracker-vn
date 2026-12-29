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


class TikiCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu sản phẩm từ sàn thương mại điện tử Tiki."""

    PLATFORM_NAME = "Tiki"
    DOMAINS = ("tiki.vn",)
    API_URL = "https://tiki.vn/api/v2/products/{product_id}"

    @staticmethod
    def extract_product_id(url: str) -> Optional[str]:
        """Trích xuất mã sản phẩm Tiki từ URL dạng ...-p12345678.html."""
        match = re.search(r"-p(\d+)\.html", url)
        if match:
            return match.group(1)
        match = re.search(r"product_id=(\d+)", url)
        return match.group(1) if match else None

    def get_price(self, url: str) -> ProductData:
        product_id = self.extract_product_id(url)
        if product_id:
            try:
                return self._fetch_via_api(product_id, url)
            except (NetworkOrBlockedError, ParseProductError) as exc:
                logger.warning("Tiki API thất bại (%s), thử phân tích HTML.", exc)

        return self._fetch_via_html(url)

    def _fetch_via_api(self, product_id: str, original_url: str) -> ProductData:
        api_endpoint = self.API_URL.format(product_id=product_id)
        try:
            resp = requests.get(
                api_endpoint,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                timeout=self.timeout,
            )
            if resp.status_code in (403, 429, 503):
                raise NetworkOrBlockedError(f"Tiki API bị chặn (HTTP {resp.status_code}).")
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise NetworkOrBlockedError(f"Lỗi kết nối Tiki API: {exc}") from exc

        name = data.get("name")
        price = self.parse_vnd_price(data.get("price"))
        original_price = self.parse_vnd_price(data.get("original_price") or data.get("list_price"))
        sold_raw = data.get("all_time_quantity_sold")
        if sold_raw is None and isinstance(data.get("quantity_sold"), dict):
            sold_raw = data["quantity_sold"].get("value")
        sold_count = self.parse_sold_count(sold_raw)
        image_url = data.get("thumbnail_url")
        if not image_url and isinstance(data.get("images"), list) and data["images"]:
            image_url = data["images"][0].get("base_url")

        if not name or price is None:
            raise ParseProductError("Không lấy được tên hoặc giá sản phẩm từ Tiki API.")

        return ProductData(
            name=name.strip(),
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
        if not image_url:
            image_url = self.extract_meta_content(soup, ("property", "og:image"))

        offers = ld.get("offers", {}) if isinstance(ld.get("offers"), dict) else {}
        price = self.parse_vnd_price(offers.get("price"))
        if price is None:
            price_el = soup.select_one(".product-price__current-price, [data-view-id='pdp_price']")
            if price_el:
                price = self.parse_vnd_price(price_el.get_text())

        if not name or price is None:
            raise ParseProductError("Không thể trích xuất dữ liệu sản phẩm từ trang Tiki.")

        return ProductData(
            name=name.strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=url,
        )
