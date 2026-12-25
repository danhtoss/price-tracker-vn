from datetime import datetime, timedelta, timezone
import secrets
from typing import Optional

from app.models import db_session
from app.models.user import User
from app.utils.logger import get_logger

logger = get_logger(__name__)


def is_valid_gmail(email: str) -> bool:
    """Kiểm tra địa chỉ email có đúng định dạng @gmail.com hay không."""
    normalized = (email or "").strip().lower()
    if "@" not in normalized:
        return False
    local, domain = normalized.split("@", 1)
    return bool(local) and domain == "gmail.com"


def generate_verification_code(user: User, ttl_minutes: int = 10) -> str:
    """Sinh mã OTP 6 số, lưu thời hạn hết hạn và trả về mã."""
    code = f"{secrets.randbelow(900000) + 100000}"
    user.verification_code = code
    user.verification_expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)
    db_session.commit()
    return code


def register_user(email: str, password: str) -> tuple[Optional[User], Optional[str]]:
    """Đăng ký tài khoản mới với mật khẩu băm và tạo mã OTP xác minh Gmail."""
    normalized_email = (email or "").strip().lower()
    if not is_valid_gmail(normalized_email):
        return None, "Vui lòng sử dụng địa chỉ @gmail.com hợp lệ."
    if not password or len(password) < 6:
        return None, "Mật khẩu phải có ít nhất 6 ký tự."

    existing = db_session.query(User).filter_by(email=normalized_email).first()
    if existing:
        return None, "Email này đã được đăng ký."

    user = User(email=normalized_email, is_verified=False)
    user.set_password(password)
    db_session.add(user)
    db_session.flush()
    generate_verification_code(user)
    logger.info("Đăng ký tài khoản mới (chờ xác minh Gmail): %s", normalized_email)
    return user, None


def verify_user_code(email: str, code: str) -> tuple[Optional[User], Optional[str]]:
    """Xác minh mã OTP 6 số cho tài khoản Gmail."""
    normalized_email = (email or "").strip().lower()
    clean_code = (code or "").strip()
    if not is_valid_gmail(normalized_email):
        return None, "Vui lòng nhập địa chỉ @gmail.com hợp lệ."
    if not clean_code or len(clean_code) != 6 or not clean_code.isdigit():
        return None, "Mã xác minh phải gồm đúng 6 chữ số."

    user = db_session.query(User).filter_by(email=normalized_email).first()
    if not user:
        return None, "Không tìm thấy tài khoản với Gmail này."
    if user.is_verified:
        return user, None
    if not user.verification_code or user.verification_code != clean_code:
        return None, "Mã xác minh không chính xác."

    expires_at = user.verification_expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at:
            return None, "Mã xác minh đã hết hạn. Vui lòng bấm Gửi lại mã."

    user.is_verified = True
    user.verification_code = None
    user.verification_expires_at = None
    db_session.commit()
    logger.info("Xác minh Gmail thành công: %s", normalized_email)
    return user, None


def authenticate_user(email: str, password: str) -> Optional[User]:
    """Xác thực thông tin đăng nhập của người dùng."""
    normalized_email = (email or "").strip().lower()
    user = db_session.query(User).filter_by(email=normalized_email).first()
    if user and user.check_password(password):
        return user
    return None
