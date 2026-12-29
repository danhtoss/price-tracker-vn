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
        """Xử lý URL trỏ tới cổng 5001, đường dẫn /mock-store/, MOCK_STORE_URL hoặc domain mock-store*.vercel.app."""
        clean_url = (url or "").strip()
        if clean_url.startswith("/mock-store/"):
            return True
        mock_env = os.getenv("MOCK_STORE_URL", "").strip().rstrip("/")
        if mock_env and clean_url.startswith(mock_env):
            return True
        parsed = urlparse(clean_url)
        host = (parsed.hostname or "").lower()
        if host in cls.DOMAINS and parsed.port == 5001:
            return True
        if host == "mock-store-vn.vercel.app":
            return True
        return host.endswith(".vercel.app") and "mock-store" in host and "/product/" in parsed.path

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

        sale_qty = item.get("sale_quantity")
        sale_sold = item.get("sale_sold")
        return ProductData(
            name=item["name"],
            price=float(item["current_price"]),
            image_url=item.get("image_url"),
            platform=item.get("platform", self.PLATFORM_NAME),
            url=item.get("url", url),
            category=item.get("category"),
            brand=item.get("brand"),
            sale_quantity=sale_qty,
            sale_sold=sale_sold,
            sale_start_at=item.get("sale_start_at"),
            sale_end_at=item.get("sale_end_at"),
            original_price=float(item["original_price"]) if item.get("original_price") else None,
            sold_count=int(sale_sold) if sale_qty is not None and sale_sold is not None else None,
        )
