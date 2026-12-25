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

        return ProductData(
            name=name.strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=url,
        )
