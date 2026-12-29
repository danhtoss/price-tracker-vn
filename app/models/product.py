from datetime import datetime, timezone
from typing import List, Optional, TYPE_CHECKING
from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base

if TYPE_CHECKING:
    from app.models.price_history import PriceHistory
    from app.models.alert import Alert


class Product(Base):
    """Mô hình sản phẩm được theo dõi trên sàn thương mại điện tử."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    platform: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    current_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    original_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sold_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_sold: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_start_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sale_end_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    price_histories: Mapped[List["PriceHistory"]] = relationship(
        "PriceHistory",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="PriceHistory.recorded_at.asc()",
    )
    alerts: Mapped[List["Alert"]] = relationship(
        "Alert", back_populates="product", cascade="all, delete-orphan"
    )

    def get_price_stats(self) -> dict:
        """Tính toán giá thấp nhất, cao nhất, trung bình và xu hướng giá."""
        prices = [h.price for h in self.price_histories]
        if not prices:
            return {
                "min_price": self.current_price,
                "max_price": self.current_price,
                "avg_price": self.current_price,
                "trend": "stable",
                "change_percent": 0.0,
                "count": 0,
            }

        min_price = min(prices)
        max_price = max(prices)
        avg_price = round(sum(prices) / len(prices), 0)

        trend = "stable"
        change_percent = 0.0
        if len(prices) >= 2 and prices[-2] > 0:
            diff = prices[-1] - prices[-2]
            change_percent = round((diff / prices[-2]) * 100, 2)
            if diff < 0:
                trend = "down"
            elif diff > 0:
                trend = "up"

        return {
            "min_price": min_price,
            "max_price": max_price,
            "avg_price": avg_price,
            "trend": trend,
            "change_percent": change_percent,
            "count": len(prices),
        }

    def get_sale_info(self) -> Optional[dict]:
        """Trả về thông tin số lượng và thời gian Flash Sale (đã chuẩn hóa UTC)."""
        if self.sale_quantity is None and self.sale_end_at is None:
            return None
        now = datetime.now(timezone.utc)
        start_at = self.sale_start_at
        end_at = self.sale_end_at
        if start_at is not None and start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone.utc)
        if end_at is not None and end_at.tzinfo is None:
            end_at = end_at.replace(tzinfo=timezone.utc)

        qty = int(self.sale_quantity) if self.sale_quantity is not None else 0
        sold = int(self.sale_sold or 0)
        remaining = max(0, qty - sold) if self.sale_quantity is not None else None
        sold_percent = round((sold / qty) * 100, 1) if qty > 0 else 0.0
        time_active = end_at is None or end_at > now
        stock_active = remaining is None or remaining > 0
        is_active = bool(time_active and stock_active)
        return {
            "is_active": is_active,
            "quantity": self.sale_quantity,
            "sold": sold,
            "remaining": remaining,
            "sold_percent": min(100.0, sold_percent),
            "start_at": start_at,
            "end_at": end_at,
            "start_iso": start_at.isoformat() if start_at else None,
            "end_iso": end_at.isoformat() if end_at else None,
        }

    def get_discount_info(self) -> dict:
        """Tính thông tin mức giảm so với giá gốc và số lượng đã bán để hiển thị trên web."""
        orig = self.original_price if self.original_price and self.original_price > self.current_price else None
        if orig is None and self.price_histories:
            max_hist = max(h.price for h in self.price_histories)
            if max_hist > self.current_price:
                orig = max_hist
        is_on_sale = orig is not None and orig > self.current_price
        discount_amount = (orig - self.current_price) if is_on_sale else 0.0
        discount_percent = round((discount_amount / orig) * 100) if is_on_sale and orig > 0 else 0
        sold = self.sold_count
        if sold is None and self.sale_sold is not None and self.sale_quantity is not None:
            sold = int(self.sale_sold)
        return {
            "is_on_sale": is_on_sale,
            "original_price": orig,
            "discount_amount": discount_amount,
            "discount_percent": int(discount_percent),
            "sold_count": sold,
        }

    def __repr__(self) -> str:
        return f"<Product id={self.id} platform={self.platform!r} price={self.current_price}>"
