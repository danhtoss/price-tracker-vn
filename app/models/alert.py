from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.product import Product


class Alert(Base):
    """Mô hình cấu hình cảnh báo giảm giá và trạng thái đã gửi thông báo."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    discount_percent: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reference_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_notified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_notified_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    user: Mapped["User"] = relationship("User", back_populates="alerts")
    product: Mapped["Product"] = relationship("Product", back_populates="alerts")

    def effective_target_price(self) -> Optional[float]:
        """Tính giá mục tiêu hiệu lực (ưu tiên target_price hoặc tính từ discount_percent)."""
        if self.target_price is not None and self.target_price > 0:
            return self.target_price
        if self.discount_percent is not None and self.discount_percent > 0 and self.reference_price > 0:
            return round(self.reference_price * (1 - self.discount_percent / 100.0), 0)
        return None

    def should_trigger(self, current_price: float) -> bool:
        """
        Kiểm tra xem có cần gửi thông báo hay không.
        Tránh gửi lặp khi giá chưa thay đổi so với lần thông báo gần nhất.
        """
        if not self.is_active or current_price <= 0:
            return False

        threshold = self.effective_target_price()
        if threshold is None or current_price > threshold:
            return False

        # Chống gửi lặp nếu đã gửi ở mức giá này hoặc thấp hơn trước đó
        if self.is_notified and self.last_notified_price is not None:
            if current_price >= self.last_notified_price:
                return False

        return True

    def mark_notified(self, price: float) -> None:
        """Đánh dấu đã gửi cảnh báo tại mức giá hiện tại."""
        self.is_notified = True
        self.last_notified_price = price
        self.last_notified_at = datetime.now(timezone.utc)

    def __repr__(self) -> str:
        return (
            f"<Alert id={self.id} user_id={self.user_id} "
            f"product_id={self.product_id} target={self.effective_target_price()}>"
        )
