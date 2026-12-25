from datetime import timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))


def format_vn_datetime(dt, fmt: str = "%d/%m/%Y %H:%M") -> str:
    """Chuyển đổi thời gian UTC sang múi giờ Việt Nam (UTC+7)."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(VN_TZ).strftime(fmt)
