import os
import re
from typing import Optional
from urllib.parse import urlparse
import requests

from app.crawlers.base import (
    BaseCrawler,
    NetworkOrBlockedError,
    ParseProductError,
    ProductData,
)


class MockStoreCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu dành riêng cho web bán hàng giả lập tại cổng 5001."""

    PLATFORM_NAME = "MockStore"
    DOMAINS = ("127.0.0.1", "localhost")

    @classmethod
    def can_handle(cls, url: str) -> bool:
        """Xử lý URL trỏ tới cổng 5001, đường dẫn /mock-store/, hoặc MOCK_STORE_URL đã cấu hình."""
        clean_url = (url or "").strip()
        if clean_url.startswith("/mock-store/"):
            return True
        mock_env = os.getenv("MOCK_STORE_URL", "").strip().rstrip("/")
        if mock_env and clean_url.startswith(mock_env):
            return True
        parsed = urlparse(clean_url)
        host = (parsed.hostname or "").lower()
        return host in cls.DOMAINS and parsed.port == 5001

    @staticmethod
    def extract_product_id(url: str) -> Optional[str]:
        match = re.search(r"/product/(\d+)", url)
        return match.group(1) if match else None

    def get_price(self, url: str) -> ProductData:
        product_id = self.extract_product_id(url)
        if not product_id:
            raise ParseProductError("URL MockStore không hợp lệ (thiếu /product/<id>).")

        if (url or "").startswith("/mock-store/"):
            from mock_store.app import catalog as mock_catalog

            prod = mock_catalog.get(int(product_id))
            if not prod:
                raise ParseProductError(f"Không tìm thấy sản phẩm #{product_id} trên MockStore.")
            item = prod.to_dict()
        else:
            parsed = urlparse(url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            api_url = f"{base}/api/products/{product_id}"
            try:
                resp = self.session.get(api_url, timeout=self.timeout)
                if resp.status_code == 404:
                    raise ParseProductError(f"Không tìm thấy sản phẩm #{product_id} trên MockStore.")
                resp.raise_for_status()
                item = resp.json()
            except requests.RequestException as exc:
                raise NetworkOrBlockedError(f"Không thể kết nối MockStore (:5001): {exc}") from exc

        return ProductData(
            name=item["name"],
            price=float(item["current_price"]),
            image_url=item.get("image_url"),
            platform=item.get("platform", self.PLATFORM_NAME),
            url=item.get("url", url),
            category=item.get("category"),
            brand=item.get("brand"),
            sale_quantity=item.get("sale_quantity"),
            sale_sold=item.get("sale_sold"),
            sale_start_at=item.get("sale_start_at"),
            sale_end_at=item.get("sale_end_at"),
        )
