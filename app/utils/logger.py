import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path


def get_logger(name: str = "price_tracker", log_dir: Path | None = None) -> logging.Logger:
    """Khởi tạo và trả về logger ghi ra console (và tệp logs/app.log khi chạy local)."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    if not os.getenv("VERCEL"):
        try:
            target_dir = log_dir or (Path(__file__).resolve().parent.parent.parent / "logs")
            target_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                target_dir / "app.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError:
            pass

    return logger
