from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import smtplib
from typing import Optional

from app.config import Config
from app.utils.datetime_utils import format_vn_datetime
from app.utils.logger import get_logger

logger = get_logger(__name__)


def format_vnd(amount: float) -> str:
    """Định dạng số tiền VNĐ dễ đọc (vd: 15.990.000₫)."""
    return f"{amount:,.0f}".replace(",", ".") + "₫"


def _send_html_email(
    recipient_email: str,
    subject: str,
    html_body: str,
    mail_config: Optional[dict] = None,
    dry_run_log: Optional[str] = None,
) -> tuple[bool, str, bool]:
    """
    Gửi email HTML qua Gmail SMTP (smtplib + email.mime).
    Trả về (thành_công, thông_điệp, is_dry_run).
    """
    cfg = mail_config or {}
    server_host = cfg.get("MAIL_SERVER", Config.MAIL_SERVER)
    server_port = int(cfg.get("MAIL_PORT", Config.MAIL_PORT))
    use_tls = cfg.get("MAIL_USE_TLS", Config.MAIL_USE_TLS)
    username = cfg.get("MAIL_USERNAME", Config.MAIL_USERNAME)
    password = cfg.get("MAIL_PASSWORD", Config.MAIL_PASSWORD)
    sender_name = cfg.get("MAIL_SENDER_NAME", Config.MAIL_SENDER_NAME)

    is_placeholder = (
        not username
        or not password
        or "your_email" in username
        or "your_16_char" in password
    )
    if is_placeholder:
        if dry_run_log:
            logger.info("%s", dry_run_log)
        else:
            logger.info("[DRY-RUN GMAIL] Tới: %s | Tiêu đề: %s", recipient_email, subject)
        return (
            True,
            f"Đã mô phỏng gửi email tới {recipient_email} (chưa cấu hình SMTP thật trong .env).",
            True,
        )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{username}>"
    msg["To"] = recipient_email
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        if server_port == 465:
            with smtplib.SMTP_SSL(server_host, server_port, timeout=15) as smtp:
                smtp.login(username, password)
                smtp.sendmail(username, [recipient_email], msg.as_string())
        else:
            with smtplib.SMTP(server_host, server_port, timeout=15) as smtp:
                if use_tls:
                    smtp.starttls()
                smtp.login(username, password)
                smtp.sendmail(username, [recipient_email], msg.as_string())
        logger.info("Đã gửi email thành công tới %s | Tiêu đề: %s", recipient_email, subject)
        return True, f"Đã gửi email tới {recipient_email}.", False
    except Exception as exc:
        logger.error("Lỗi khi gửi email tới %s: %s", recipient_email, exc)
        return False, f"Lỗi gửi email: {exc}", False


def send_price_drop_email(
    recipient_email: str,
    product_name: str,
    platform: str,
    product_url: str,
    current_price: float,
    target_price: float,
    mail_config: Optional[dict] = None,
    sale_info: Optional[dict] = None,
) -> tuple[bool, str]:
    """Gửi email thông báo giảm giá qua Gmail SMTP (tự động Dry-Run nếu chưa cấu hình)."""
    subject = f"[Giảm giá - {platform}] {product_name} chỉ còn {format_vnd(current_price)}!"
    sale_rows = ""
    if sale_info and sale_info.get("is_active"):
        if sale_info.get("quantity") is not None:
            sale_rows += (
                f'<p style="margin: 5px 0;"><strong>Số lượng sale:</strong> '
                f'Còn {sale_info["remaining"]}/{sale_info["quantity"]} suất</p>'
            )
        if sale_info.get("end_at") is not None:
            sale_rows += (
                f'<p style="margin: 5px 0;"><strong>Thời gian kết thúc:</strong> '
                f'{format_vn_datetime(sale_info["end_at"], "%H:%M %d/%m/%Y")}</p>'
            )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; border: 1px solid #e0e0e0; border-radius: 8px; padding: 20px;">
        <h2 style="color: #d32f2f; margin-top: 0;">Thông báo giảm giá sản phẩm!</h2>
        <p>Xin chào <strong>{recipient_email}</strong>,</p>
        <p>Sản phẩm bạn đang theo dõi trên <strong>{platform}</strong> đã giảm giá chạm ngưỡng mong muốn:</p>
        <div style="background-color: #f8f9fa; padding: 15px; border-radius: 6px; margin: 15px 0;">
            <p style="margin: 5px 0;"><strong>Sản phẩm:</strong> {product_name}</p>
            <p style="margin: 5px 0;"><strong>Giá hiện tại:</strong> <span style="color: #d32f2f; font-size: 18px; font-weight: bold;">{format_vnd(current_price)}</span></p>
            <p style="margin: 5px 0;"><strong>Ngưỡng bạn đã đặt:</strong> {format_vnd(target_price)}</p>
            {sale_rows}
        </div>
        <p>
            <a href="{product_url}" style="display: inline-block; background-color: #059669; color: #ffffff; padding: 10px 20px; text-decoration: none; border-radius: 5px; font-weight: bold;">
                Xem sản phẩm ngay
            </a>
        </p>
        <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
        <p style="font-size: 12px; color: #777;">Email tự động từ hệ thống Theo dõi giá sản phẩm (BTL Python).</p>
    </div>
    """
    dry_log = (
        f"[DRY-RUN GMAIL] Tới: {recipient_email} | Tiêu đề: {subject} | "
        f"Giá mới: {format_vnd(current_price)} (Ngưỡng: {format_vnd(target_price)})"
    )
    ok, msg, is_dry = _send_html_email(
        recipient_email, subject, html_body, mail_config=mail_config, dry_run_log=dry_log
    )
    if ok and not is_dry:
        msg = f"Đã gửi email cảnh báo tới {recipient_email}."
    return ok, msg


def send_verification_otp_email(
    recipient_email: str,
    otp_code: str,
    purpose: str = "xác minh tài khoản",
    mail_config: Optional[dict] = None,
) -> tuple[bool, str, bool]:
    """Gửi mã OTP xác minh 6 số qua Gmail SMTP (hiển thị mã trong thông báo nếu Dry-Run)."""
    subject = f"[PriceTracker VN] Mã xác minh Gmail: {otp_code}"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto; border: 1px solid #a7f3d0; border-radius: 10px; padding: 24px;">
        <h2 style="color: #059669; margin-top: 0;">Xác minh địa chỉ Gmail</h2>
        <p>Xin chào <strong>{recipient_email}</strong>,</p>
        <p>Mã xác minh 6 số để <strong>{purpose}</strong> trên <strong>PriceTracker VN</strong> của bạn là:</p>
        <div style="background-color: #ecfdf5; border: 1px dashed #059669; border-radius: 8px; padding: 16px; text-align: center; margin: 18px 0;">
            <span style="font-size: 32px; font-weight: bold; letter-spacing: 8px; color: #064e3b;">{otp_code}</span>
        </div>
        <p style="font-size: 13px; color: #475569;">Mã này có hiệu lực trong <strong>10 phút</strong>. Vui lòng không chia sẻ mã cho người khác.</p>
        <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 20px 0;">
        <p style="font-size: 12px; color: #64748b;">Nếu bạn không thực hiện yêu cầu này, hãy bỏ qua email.</p>
    </div>
    """
    dry_log = f"[DRY-RUN OTP] Tới: {recipient_email} | Mục đích: {purpose} | Mã OTP: {otp_code}"
    ok, msg, is_dry = _send_html_email(
        recipient_email, subject, html_body, mail_config=mail_config, dry_run_log=dry_log
    )
    if ok and is_dry:
        return True, f"Chế độ mô phỏng — Mã xác minh Gmail của bạn là: {otp_code}", True
    if ok:
        return (
            True,
            f"Đã gửi mã xác minh 6 số tới {recipient_email}. Vui lòng kiểm tra hộp thư Gmail.",
            False,
        )
    return False, msg, False
