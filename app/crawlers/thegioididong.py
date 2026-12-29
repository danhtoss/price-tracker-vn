import re
from app.crawlers.base import BaseCrawler, ParseProductError, ProductData


class TheGioiDiDongCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu sản phẩm từ Thế Giới Di Động (thegioididong.com)."""

    PLATFORM_NAME = "Thế Giới Di Động"
    DOMAINS = ("thegioididong.com", "dienmayxanh.com")

    def get_price(self, url: str) -> ProductData:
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
            for selector in (
                ".box-price-present",
                ".bs_price strong",
                ".area_price strong",
                ".price-one .box-price-present",
            ):
                el = soup.select_one(selector)
                if el:
                    price = self.parse_vnd_price(el.get_text())
                    if price:
                        break

        if not name or price is None:
            raise ParseProductError(
                "Không thể trích xuất tên hoặc giá sản phẩm từ Thế Giới Di Động."
            )

        raw_html = str(soup)
        original_price = None
        m_sys = re.search(r'\\?"sysPrice\\?"\s*:\s*(\d{5,})', raw_html)
        if m_sys:
            cand = self.parse_vnd_price(m_sys.group(1))
            if cand and cand > price:
                original_price = cand
        if original_price is None:
            for selector in (".box-price-old", ".price-old", ".old-price"):
                el = soup.select_one(selector)
                if el:
                    cand = self.parse_vnd_price(el.get_text())
                    if cand and cand > price:
                        original_price = cand
                        break

        sold_count = None
        m_sold = re.search(r"Đã bán\s*([\d.,]+\s*(?:tr|m|k|nghìn|triệu)?)", soup.get_text(" ", strip=True), re.I)
        if m_sold:
            sold_count = self.parse_sold_count(m_sold.group(1))

        return ProductData(
            name=name.strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=url,
            original_price=original_price,
            sold_count=sold_count,
        )
