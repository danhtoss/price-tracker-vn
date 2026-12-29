import re
from app.crawlers.base import BaseCrawler, ParseProductError, ProductData


class FPTShopCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu sản phẩm từ FPT Shop (fptshop.com.vn)."""

    PLATFORM_NAME = "FPT Shop"
    DOMAINS = ("fptshop.com.vn",)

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
        if not image_url:
            image_url = self.extract_meta_content(soup, ("property", "og:image"))

        offers = ld.get("offers", {}) if isinstance(ld.get("offers"), dict) else {}
        price = self.parse_vnd_price(offers.get("price"))

        if price is None:
            meta_price = self.extract_meta_content(soup, ("property", "product:price:amount"))
            price = self.parse_vnd_price(meta_price)

        if price is None:
            for selector in (
                ".st-price-main",
                ".st-price__left .st-price-main",
                "[data-testid='product-price']",
            ):
                el = soup.select_one(selector)
                if el:
                    price = self.parse_vnd_price(el.get_text())
                    if price:
                        break

        if not name or price is None:
            raise ParseProductError("Không thể trích xuất tên hoặc giá sản phẩm từ FPT Shop.")

        original_price = None
        for el in soup.select(".line-through, .st-price-sub, del"):
            cand = self.parse_vnd_price(el.get_text())
            if cand and cand > price and cand <= price * 3:
                original_price = cand
                break
        if original_price is None:
            m_mkt = re.search(r'"marketPrice"\s*:\s*(\d{5,})', str(soup))
            if m_mkt:
                cand = self.parse_vnd_price(m_mkt.group(1))
                if cand and cand > price:
                    original_price = cand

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
