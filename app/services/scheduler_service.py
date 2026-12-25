from apscheduler.schedulers.background import BackgroundScheduler

from app.utils.logger import get_logger

logger = get_logger(__name__)
scheduler = BackgroundScheduler(daemon=True)


def start_scheduler(app) -> BackgroundScheduler:
    """Khởi động bộ lập lịch chạy nền APScheduler để cập nhật giá định kỳ."""
    if scheduler.running:
        return scheduler

    interval_hours = app.config.get("CRAWL_INTERVAL_HOURS", 3)
    mail_config = {
        "MAIL_SERVER": app.config.get("MAIL_SERVER"),
        "MAIL_PORT": app.config.get("MAIL_PORT"),
        "MAIL_USE_TLS": app.config.get("MAIL_USE_TLS"),
        "MAIL_USERNAME": app.config.get("MAIL_USERNAME"),
        "MAIL_PASSWORD": app.config.get("MAIL_PASSWORD"),
        "MAIL_SENDER_NAME": app.config.get("MAIL_SENDER_NAME"),
    }

    def scheduled_price_check():
        from app.models import db_session
        from app.services.product_service import update_all_products

        logger.info("Bắt đầu tác vụ nền cập nhật giá định kỳ (chu kỳ %s giờ)...", interval_hours)
        try:
            update_all_products(mail_config=mail_config)
        finally:
            db_session.remove()

    scheduler.add_job(
        func=scheduled_price_check,
        trigger="interval",
        hours=interval_hours,
        id="periodic_price_crawl",
        replace_existing=True,
    )

    def scheduled_mock_sync():
        from app.models import db_session
        from app.services.mock_sync_service import sync_mock_changes

        try:
            sync_mock_changes(mail_config=mail_config)
        finally:
            db_session.remove()

    scheduler.add_job(
        func=scheduled_mock_sync,
        trigger="interval",
        seconds=15,
        id="mock_store_sync",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("APScheduler đã khởi động (chu kỳ %s giờ/lần).", interval_hours)
    return scheduler
