from abc import ABC, abstractmethod
from dataclasses import dataclass
import json
import re
from typing import Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from app.utils.logger import get_logger

logger = get_logger(__name__)


class CrawlerError(Exception):
    """Ngoại lệ cơ sở cho quá trình thu thập dữ liệu sản phẩm."""


class InvalidURLError(CrawlerError):
    """URL không hợp lệ."""


class UnsupportedPlatformError(CrawlerError):
    """Sàn thương mại điện tử chưa được hỗ trợ."""


class NetworkOrBlockedError(CrawlerError):
    """Lỗi kết nối mạng hoặc bị sàn chặn truy cập."""


class ParseProductError(CrawlerError):
    """Không thể trích xuất thông tin tên hoặc giá sản phẩm từ trang."""


@dataclass
class ProductData:
    """Cấu trúc dữ liệu chuẩn trả về từ mọi crawler."""

    name: str
    price: float
    image_url: Optional[str]
    platform: str
    url: str
    category: Optional[str] = None
    brand: Optional[str] = None
    sale_quantity: Optional[int] = None
    sale_sold: Optional[int] = None
    sale_start_at: Optional[str] = None
    sale_end_at: Optional[str] = None
    original_price: Optional[float] = None
    sold_count: Optional[int] = None


class BaseCrawler(ABC):
    """Lớp cơ sở trừu tượng định nghĩa giao diện chung cho các bộ thu thập dữ liệu."""

    PLATFORM_NAME: str = "Unknown"
    DOMAINS: tuple[str, ...] = ()
    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(self.DEFAULT_HEADERS)

    @classmethod
    def can_handle(cls, url: str) -> bool:
        """Kiểm tra URL có thuộc sàn mà crawler này phụ trách hay không."""
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        return any(domain in host for domain in cls.DOMAINS)

    @abstractmethod
    def get_price(self, url: str) -> ProductData:
        """Thu thập thông tin sản phẩm (tên, ảnh, giá) từ URL."""

    def fetch_html(self, url: str) -> BeautifulSoup:
        """Tải nội dung HTML từ URL và chuyển thành đối tượng BeautifulSoup."""
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code in (403, 429, 503):
                raise NetworkOrBlockedError(
                    f"{self.PLATFORM_NAME} từ chối truy cập (HTTP {resp.status_code})."
                )
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "lxml")
        except requests.Timeout as exc:
            raise NetworkOrBlockedError(
                f"Quá thời gian kết nối tới {self.PLATFORM_NAME}: {exc}"
            ) from exc
        except requests.RequestException as exc:
            raise NetworkOrBlockedError(
                f"Lỗi mạng khi truy cập {self.PLATFORM_NAME}: {exc}"
            ) from exc

    @staticmethod
    def parse_vnd_price(raw_text: str | float | int | None) -> Optional[float]:
        """Chuẩn hóa chuỗi giá tiền Việt Nam (vd: '29.990.000₫') thành số thực."""
        if raw_text is None:
            return None
        if isinstance(raw_text, (int, float)):
            return float(raw_text) if raw_text > 0 else None

        digits = re.sub(r"[^\d]", "", str(raw_text))
        if not digits:
            return None
        value = float(digits)
        return value if value > 0 else None

    @staticmethod
    def parse_sold_count(raw_text: str | int | float | None) -> Optional[int]:
        """Chuẩn hóa số lượng đã bán (vd: 'Đã bán 8,1k' -> 8100, '1.2k' -> 1200, 520 -> 520)."""
        if raw_text is None:
            return None
        if isinstance(raw_text, (int, float)):
            return int(raw_text) if raw_text >= 0 else None
        text = str(raw_text).strip().lower()
        if not text:
            return None
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*(tr|m|k|nghìn|nghin|triệu|trieu)?", text)
        if not match:
            return None
        num_str, unit = match.group(1), (match.group(2) or "")
        if unit in ("k", "nghìn", "nghin"):
            return int(round(float(num_str.replace(",", ".")) * 1000))
        if unit in ("tr", "m", "triệu", "trieu"):
            return int(round(float(num_str.replace(",", ".")) * 1_000_000))
        digits = re.sub(r"[^\d]", "", num_str)
        return int(digits) if digits else None

    @staticmethod
    def extract_json_ld(soup: BeautifulSoup) -> dict:
        """Trích xuất dữ liệu có cấu trúc JSON-LD (schema.org/Product) nếu trang có cung cấp."""
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                raw = script.string or script.get_text()
                if not raw:
                    continue
                data = json.loads(raw)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    item_type = item.get("@type")
                    if item_type == "Product":
                        return item
                    if item_type == "ProductGroup":
                        variants = item.get("hasVariant") or []
                        if isinstance(variants, list) and variants and isinstance(variants[0], dict):
                            merged = dict(item)
                            merged.setdefault("name", variants[0].get("name"))
                            merged.setdefault("image", variants[0].get("image"))
                            merged["offers"] = variants[0].get("offers", {})
                            return merged
                        return item
            except (json.JSONDecodeError, TypeError):
                continue
        return {}

    @staticmethod
    def extract_meta_content(soup: BeautifulSoup, *attrs: tuple[str, str]) -> Optional[str]:
        """Tìm giá trị thẻ meta theo cặp (attr_name, attr_value)."""
        for attr_name, attr_val in attrs:
            tag = soup.find("meta", attrs={attr_name: attr_val})
            if tag and tag.get("content"):
                return str(tag["content"]).strip()
        return None
