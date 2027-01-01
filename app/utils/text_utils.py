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
    """Khớp từ khóa không dấu, đảo thứ tự từ, hỗ trợ từ đồng nghĩa tiếng Việt (vd: tai nghe sony, máy tính -> laptop)."""
    norm_h = normalize_vi(haystack)
    norm_q = normalize_vi(query)
    if not norm_q:
        return True
    if norm_q in norm_h:
        return True
    for key, syns in sorted(_SEARCH_SYNONYMS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if key in norm_q:
            key_matched = (key in norm_h) or any(s in norm_h for s in syns)
            rest_tokens = [t for t in norm_q.replace(key, " ").split() if len(t) >= 2]
            return key_matched and all(t in norm_h for t in rest_tokens)
    tokens = [t for t in norm_q.split() if len(t) >= 2]
    if len(tokens) >= 2:
        return all(tok in norm_h for tok in tokens)
    return False
