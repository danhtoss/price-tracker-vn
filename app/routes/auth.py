from functools import wraps
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for

from app.models import db_session
from app.models.user import User
from app.services.auth_service import (
    authenticate_user,
    generate_verification_code,
    is_valid_gmail,
    register_user,
    verify_user_code,
)
from app.services.email_service import send_verification_otp_email

auth_bp = Blueprint("auth", __name__)


def _get_mail_config() -> dict:
    return {
        "MAIL_SERVER": current_app.config.get("MAIL_SERVER"),
        "MAIL_PORT": current_app.config.get("MAIL_PORT"),
        "MAIL_USE_TLS": current_app.config.get("MAIL_USE_TLS"),
        "MAIL_USERNAME": current_app.config.get("MAIL_USERNAME"),
        "MAIL_PASSWORD": current_app.config.get("MAIL_PASSWORD"),
        "MAIL_SENDER_NAME": current_app.config.get("MAIL_SENDER_NAME"),
    }


def login_required(view):
    """Decorator yêu cầu người dùng phải đăng nhập trước khi truy cập."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Vui lòng đăng nhập để sử dụng chức năng này.", "warning")
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped_view


@auth_bp.before_app_request
def load_logged_in_user():
    """Nạp thông tin người dùng hiện tại từ session vào biến g.user."""
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
    else:
        g.user = db_session.get(User, user_id)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if password != confirm:
            flash("Mật khẩu xác nhận không khớp.", "danger")
            return render_template("register.html")

        user, error = register_user(email, password)
        if error:
            flash(error, "danger")
            return render_template("register.html")

        sent, msg, _ = send_verification_otp_email(
            user.email,
            user.verification_code or "",
            purpose="đăng ký tài khoản",
            mail_config=_get_mail_config(),
        )
        session["pending_verify_email"] = user.email
        flash(msg, "info" if sent else "danger")
        return redirect(url_for("auth.verify_email"))

    return render_template("register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        if not is_valid_gmail(email):
            flash("Vui lòng đăng nhập bằng địa chỉ @gmail.com hợp lệ.", "danger")
            return render_template("login.html")

        user = authenticate_user(email, password)
        if user is None:
            flash("Email hoặc mật khẩu không đúng.", "danger")
            return render_template("login.html")

        if not user.is_verified:
            otp_code = generate_verification_code(user)
            sent, msg, _ = send_verification_otp_email(
                user.email,
                otp_code,
                purpose="đăng nhập",
                mail_config=_get_mail_config(),
            )
            session["pending_verify_email"] = user.email
            flash(f"Tài khoản chưa xác minh Gmail. {msg}", "warning" if sent else "danger")
            return redirect(url_for("auth.verify_email"))

        saved_prefs_done = session.get("preferences_done")
        saved_prefs = session.get("preferences")
        saved_show_mock = session.get("show_mock")
        session.clear()
        session["user_id"] = user.id
        if saved_prefs_done is not None:
            session["preferences_done"] = saved_prefs_done
        if saved_prefs is not None:
            session["preferences"] = saved_prefs
        if saved_show_mock is not None:
            session["show_mock"] = saved_show_mock
        flash(f"Chào mừng {user.email} quay trở lại!", "success")
        return redirect(url_for("main.index"))

    return render_template("login.html")


@auth_bp.route("/verify-email", methods=["GET", "POST"])
def verify_email():
    pending_email = session.get("pending_verify_email", "")
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        code = request.form.get("code", "").strip()
        session["pending_verify_email"] = email

        user, error = verify_user_code(email, code)
        if error:
            flash(error, "danger")
            return render_template("verify_email.html", email=email)

        session.clear()
        session["user_id"] = user.id
        flash("Xác minh Gmail thành công! Bạn đã được đăng nhập.", "success")
        return redirect(url_for("main.index"))

    return render_template("verify_email.html", email=pending_email)


@auth_bp.route("/verify-email/resend", methods=["POST"])
def resend_verification():
    email = request.form.get("email", "").strip().lower() or session.get("pending_verify_email", "")
    if not is_valid_gmail(email):
        flash("Vui lòng nhập địa chỉ @gmail.com hợp lệ để gửi lại mã.", "danger")
        return redirect(url_for("auth.verify_email"))

    user = db_session.query(User).filter_by(email=email).first()
    if not user:
        flash("Không tìm thấy tài khoản với Gmail này.", "danger")
        return redirect(url_for("auth.verify_email"))
    if user.is_verified:
        flash("Tài khoản này đã được xác minh trước đó. Bạn có thể đăng nhập ngay.", "info")
        return redirect(url_for("auth.login"))

    otp_code = generate_verification_code(user)
    sent, msg, _ = send_verification_otp_email(
        user.email,
        otp_code,
        purpose="xác minh tài khoản",
        mail_config=_get_mail_config(),
    )
    session["pending_verify_email"] = user.email
    flash(msg, "info" if sent else "danger")
    return redirect(url_for("auth.verify_email"))


@auth_bp.route("/logout")
def logout():
    session.clear()
    flash("Bạn đã đăng xuất.", "info")
    return redirect(url_for("main.index"))
