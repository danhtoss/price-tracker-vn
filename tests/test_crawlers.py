import pytest

from app.crawlers import (
    BaseCrawler,
    CellphoneSCrawler,
    FPTShopCrawler,
    InvalidURLError,
    ShopeeCrawler,
    TheGioiDiDongCrawler,
    TikiCrawler,
    UnsupportedPlatformError,
    get_crawler_for_url,
)


def test_parse_vnd_price():
    assert BaseCrawler.parse_vnd_price("29.990.000₫") == 29990000.0
    assert BaseCrawler.parse_vnd_price("6,990,000 đ") == 6990000.0
    assert BaseCrawler.parse_vnd_price(1500000) == 1500000.0
    assert BaseCrawler.parse_vnd_price("Liên hệ") is None


def test_crawler_routing():
    assert isinstance(get_crawler_for_url("https://tiki.vn/sp-p12345.html"), TikiCrawler)
    assert isinstance(
        get_crawler_for_url("https://www.thegioididong.com/dtdd/iphone-15"),
        TheGioiDiDongCrawler,
    )
    assert isinstance(
        get_crawler_for_url("https://cellphones.com.vn/iphone-15.html"),
        CellphoneSCrawler,
    )
    assert isinstance(
        get_crawler_for_url("https://fptshop.com.vn/dien-thoai/iphone-15"),
        FPTShopCrawler,
    )
    assert isinstance(
        get_crawler_for_url("https://shopee.vn/ao-thun-nam-i.123456.7890123"),
        ShopeeCrawler,
    )


def test_crawler_invalid_and_unsupported_urls():
    with pytest.raises(InvalidURLError):
        get_crawler_for_url("")
    with pytest.raises(InvalidURLError):
        get_crawler_for_url("tiki.vn/khong-co-http")
    with pytest.raises(UnsupportedPlatformError):
        get_crawler_for_url("https://example.com/product/1")


def test_tiki_extract_product_id():
    assert TikiCrawler.extract_product_id("https://tiki.vn/apple-iphone-15-p271973414.html") == "271973414"
    assert TikiCrawler.extract_product_id("https://tiki.vn/abc?product_id=998877") == "998877"
    assert TikiCrawler.extract_product_id("https://tiki.vn/danh-muc") is None


def test_shopee_extract_ids():
    assert ShopeeCrawler.extract_ids("https://shopee.vn/ao-thun-i.112233.44556677") == ("112233", "44556677")
    assert ShopeeCrawler.extract_ids("https://shopee.vn/product/112233/44556677") == ("112233", "44556677")
    assert ShopeeCrawler.extract_ids("https://shopee.vn/flash_sale") == (None, None)
