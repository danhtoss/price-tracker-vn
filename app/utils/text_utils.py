import unicodedata

_SEARCH_SYNONYMS = {
    "may tinh xach tay": ("laptop", "macbook", "notebook"),
    "may tinh": ("laptop", "macbook", "pc", "may tinh bang", "ipad"),
    "dien thoai": ("iphone", "galaxy", "smartphone", "redmi", "xiaomi", "oppo"),
    "tai nghe": ("headphone", "airpods", "earbuds", "buds", "wh-1000"),
    "dong ho": ("watch", "smartwatch", "band", "garmin"),
}


def normalize_vi(text: str) -> str:
    """Chuyển chuỗi tiếng Việt có dấu thành không dấu, chữ thường để tìm kiếm linh hoạt."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower().strip()


def matches_vi_query(haystack: str, query: str) -> bool:
    """Khớp từ khóa không dấu, hỗ trợ từ đồng nghĩa tiếng Việt (vd: máy tính -> laptop)."""
    norm_h = normalize_vi(haystack)
    norm_q = normalize_vi(query)
    if not norm_q:
        return True
    if norm_q in norm_h:
        return True
    for key, syns in _SEARCH_SYNONYMS.items():
        if key in norm_q:
            return any(s in norm_h for s in syns)
    return False
