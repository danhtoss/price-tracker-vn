from urllib.parse import urlparse

from app.crawlers.base import (
    BaseCrawler,
    CrawlerError,
    InvalidURLError,
    NetworkOrBlockedError,
    ParseProductError,
    ProductData,
    UnsupportedPlatformError,
)
from app.crawlers.cellphones import CellphoneSCrawler
from app.crawlers.fptshop import FPTShopCrawler
from app.crawlers.mock_store import MockStoreCrawler
from app.crawlers.shopee import ShopeeCrawler
from app.crawlers.thegioididong import TheGioiDiDongCrawler
from app.crawlers.tiki import TikiCrawler

CRAWLER_CLASSES: list[type[BaseCrawler]] = [
    MockStoreCrawler,
    TikiCrawler,
    TheGioiDiDongCrawler,
    CellphoneSCrawler,
    FPTShopCrawler,
    ShopeeCrawler,
]


def get_crawler_for_url(url: str) -> BaseCrawler:
    """Chọn crawler phù hợp dựa trên tên miền của URL."""
    if not url or not isinstance(url, str):
        raise InvalidURLError("Đường dẫn sản phẩm không được để trống.")

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InvalidURLError("Đường dẫn phải bắt đầu bằng http:// hoặc https://.")

    for crawler_cls in CRAWLER_CLASSES:
        if crawler_cls.can_handle(url):
            return crawler_cls()

    supported = ", ".join(cls.PLATFORM_NAME for cls in CRAWLER_CLASSES)
    raise UnsupportedPlatformError(
        f"Sàn thương mại điện tử chưa được hỗ trợ. Các sàn hiện hỗ trợ: {supported}."
    )


def get_price(url: str) -> ProductData:
    """
    Giao diện chuẩn dùng chung để thu thập thông tin sản phẩm từ URL.
    Trả về ProductData(name, price, image_url, platform, url).
    """
    crawler = get_crawler_for_url(url)
    return crawler.get_price(url.strip())


__all__ = [
    "BaseCrawler",
    "CrawlerError",
    "InvalidURLError",
    "UnsupportedPlatformError",
    "NetworkOrBlockedError",
    "ParseProductError",
    "ProductData",
    "TikiCrawler",
    "TheGioiDiDongCrawler",
    "CellphoneSCrawler",
    "FPTShopCrawler",
    "MockStoreCrawler",
    "ShopeeCrawler",
    "get_crawler_for_url",
    "get_price",
]
