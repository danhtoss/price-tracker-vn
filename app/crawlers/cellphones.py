from app.crawlers.base import BaseCrawler, ParseProductError, ProductData


class CellphoneSCrawler(BaseCrawler):
    """Bộ thu thập dữ liệu sản phẩm từ CellphoneS (cellphones.com.vn)."""

    PLATFORM_NAME = "CellphoneS"
    DOMAINS = ("cellphones.com.vn",)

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
                ".product__price--show",
                ".tpt---sale-price",
                ".box-info__box-price .product__price--show",
            ):
                el = soup.select_one(selector)
                if el:
                    price = self.parse_vnd_price(el.get_text())
                    if price:
                        break

        if not name or price is None:
            raise ParseProductError("Không thể trích xuất tên hoặc giá sản phẩm từ CellphoneS.")

        return ProductData(
            name=name.strip(),
            price=price,
            image_url=image_url,
            platform=self.PLATFORM_NAME,
            url=url,
        )
