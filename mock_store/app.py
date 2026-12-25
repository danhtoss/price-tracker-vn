from datetime import datetime, timezone
from html import escape
import json
import math
import os
from pathlib import Path
import sys

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.utils.datetime_utils import format_vn_datetime  # noqa: E402
from mock_store.catalog import CATEGORIES, STORES, MockCatalog  # noqa: E402

app = Flask(__name__, template_folder="templates")
IS_VERCEL = bool(os.getenv("VERCEL"))
MOCK_BASE_URL = "/mock-store" if IS_VERCEL else "http://127.0.0.1:5001"
MAIN_APP_URL = "/" if IS_VERCEL else "http://127.0.0.1:5000"
catalog = MockCatalog(base_url=MOCK_BASE_URL)


@app.context_processor
def inject_mock_urls():
    return {"main_app_url": MAIN_APP_URL, "is_vercel": IS_VERCEL}

_CATEGORY_COLORS = {
    "Điện thoại": ("#0d6efd", "#e7f1ff"),
    "Laptop": ("#6610f2", "#f0e8ff"),
    "Tai nghe": ("#d63384", "#fce8f3"),
    "Máy tính bảng": ("#198754", "#e8f6ef"),
    "Đồng hồ thông minh": ("#fd7e14", "#fff3e6"),
}


@app.template_filter("vnd")
def format_vnd(amount: float) -> str:
    return f"{amount:,.0f}".replace(",", ".") + "₫"


@app.template_filter("vn_time")
def vn_time_filter(value, fmt: str = "%d/%m/%Y %H:%M") -> str:
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return format_vn_datetime(value, fmt)


@app.route("/")
def store_home():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    platform = request.args.get("platform", "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    per_page = 24

    products, total = catalog.list_products(
        q=q, category=category, platform=platform, page=page, per_page=per_page
    )
    total_pages = max(1, math.ceil(total / per_page))
    return render_template(
        "store.html",
        products=products,
        total=total,
        page=page,
        total_pages=total_pages,
        q=q,
        category=category,
        platform=platform,
        categories=[c[0] for c in CATEGORIES],
        stores=STORES,
    )


@app.route("/product/<int:product_id>")
def product_detail(product_id: int):
    product = catalog.get(product_id)
    if not product:
        return "Không tìm thấy sản phẩm", 404
    offer = {
        "@type": "Offer",
        "price": product.current_price,
        "priceCurrency": "VND",
    }
    if product.sale_end_at:
        offer["priceValidUntil"] = product.sale_end_at
    ld_json = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": product.name,
            "image": product.image_url,
            "brand": {"@type": "Brand", "name": product.brand},
            "category": product.category,
            "offers": offer,
        },
        ensure_ascii=False,
    )
    return render_template("product.html", product=product, ld_json=ld_json)


def _category_icon_svg(category: str, fg: str, bg: str) -> str:
    """Vẽ minh họa vector sản phẩm theo từng danh mục."""
    if category == "Điện thoại":
        return (
            f'<rect x="52" y="60" width="54" height="96" rx="9" fill="#1e293b" stroke="{fg}" stroke-width="2.5"/>'
            f'<rect x="57" y="68" width="44" height="76" rx="4" fill="{bg}"/>'
            f'<rect x="71" y="71" width="16" height="4" rx="2" fill="#1e293b"/>'
            f'<circle cx="79" cy="149" r="2.5" fill="#94a3b8"/>'
        )
    if category == "Laptop":
        return (
            f'<rect x="34" y="68" width="90" height="58" rx="5" fill="#1e293b" stroke="{fg}" stroke-width="2.5"/>'
            f'<rect x="40" y="74" width="78" height="46" rx="2" fill="{bg}"/>'
            f'<path d="M24 129 h110 l-6 12 h-98 z" fill="#475569"/>'
            f'<rect x="68" y="132" width="22" height="3" rx="1.5" fill="#cbd5e1"/>'
        )
    if category == "Tai nghe":
        return (
            f'<path d="M46 112 v-14 a33 33 0 0 1 66 0 v14" fill="none" stroke="{fg}" stroke-width="7" stroke-linecap="round"/>'
            f'<rect x="38" y="106" width="18" height="34" rx="7" fill="#1e293b" stroke="{fg}" stroke-width="2"/>'
            f'<rect x="102" y="106" width="18" height="34" rx="7" fill="#1e293b" stroke="{fg}" stroke-width="2"/>'
        )
    if category == "Máy tính bảng":
        return (
            f'<rect x="42" y="62" width="74" height="94" rx="8" fill="#1e293b" stroke="{fg}" stroke-width="2.5"/>'
            f'<rect x="48" y="70" width="62" height="78" rx="3" fill="{bg}"/>'
            f'<circle cx="79" cy="151" r="2.2" fill="#94a3b8"/>'
        )
    # Đồng hồ thông minh
    return (
        f'<rect x="66" y="54" width="26" height="18" rx="4" fill="#475569"/>'
        f'<rect x="66" y="138" width="26" height="18" rx="4" fill="#475569"/>'
        f'<rect x="52" y="70" width="54" height="70" rx="14" fill="#1e293b" stroke="{fg}" stroke-width="3"/>'
        f'<rect x="59" y="77" width="40" height="56" rx="10" fill="{bg}"/>'
        f'<path d="M79 92 v14 l10 6" fill="none" stroke="{fg}" stroke-width="3" stroke-linecap="round"/>'
    )


@app.route("/svg/<int:product_id>.svg")
def product_svg(product_id: int):
    product = catalog.get(product_id)
    if not product:
        return "Not Found", 404
    fg, bg = _CATEGORY_COLORS.get(product.category, ("#0d6efd", "#f1f3f5"))
    brand = escape(product.brand)
    model = escape(f"{product.model} {product.variant}")
    store = escape(product.platform)
    icon_svg = _category_icon_svg(product.category, fg, bg)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="320" height="220" viewBox="0 0 320 220">
  <rect width="320" height="220" rx="14" fill="{bg}"/>
  <rect x="14" y="14" width="292" height="192" rx="10" fill="#ffffff" stroke="{fg}" stroke-width="2" stroke-opacity="0.25"/>
  <rect x="26" y="24" width="104" height="22" rx="11" fill="{fg}"/>
  <text x="78" y="39" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="bold" fill="#ffffff" text-anchor="middle">{store}</text>
  {icon_svg}
  <text x="212" y="96" font-family="Segoe UI, Arial, sans-serif" font-size="22" font-weight="bold" fill="{fg}" text-anchor="middle">{brand}</text>
  <text x="212" y="122" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="600" fill="#334155" text-anchor="middle">{model}</text>
  <text x="212" y="148" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#64748b" text-anchor="middle">MockStore #{product.id}</text>
</svg>"""
    return Response(svg, mimetype="image/svg+xml")


@app.route("/admin")
def admin_panel():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    platform = request.args.get("platform", "").strip()
    only_sale = request.args.get("only_sale", "").strip() == "1"
    page = max(1, request.args.get("page", 1, type=int))
    per_page = 20

    products, total = catalog.list_products(
        q=q,
        category=category,
        platform=platform,
        page=page,
        per_page=per_page,
        only_discounted=only_sale,
    )
    total_pages = max(1, math.ceil(total / per_page))
    return render_template(
        "admin.html",
        products=products,
        total=total,
        discounted_count=catalog.count_discounted(),
        only_sale=only_sale,
        page=page,
        total_pages=total_pages,
        q=q,
        category=category,
        platform=platform,
        categories=[c[0] for c in CATEGORIES],
        stores=STORES,
    )


@app.route("/admin/random-sale", methods=["POST"])
def admin_random_sale():
    try:
        count = int(request.form.get("count", "10").strip() or 10)
        min_pct = int(request.form.get("min_percent", "10").strip() or 10)
        max_pct = int(request.form.get("max_percent", "35").strip() or 35)
        duration_min = int(request.form.get("duration_minutes", "30").strip() or 30)
    except ValueError:
        return redirect(url_for("admin_panel"))
    count = max(1, min(50, count))
    min_pct = max(5, min(80, min_pct))
    max_pct = max(min_pct, min(90, max_pct))
    duration_min = max(1, min(10080, duration_min))
    catalog.apply_random_flash_sale(
        count=count,
        min_percent=min_pct,
        max_percent=max_pct,
        duration_minutes=duration_min,
    )
    return redirect(url_for("admin_panel", only_sale=1))


@app.route("/admin/restore-all", methods=["POST"])
def admin_restore_all():
    catalog.restore_all_discounts()
    return redirect(url_for("admin_panel"))


@app.route("/admin/discount/<int:product_id>", methods=["POST"])
def admin_discount(product_id: int):
    pct_raw = request.form.get("discount_percent", "").strip()
    price_raw = request.form.get("new_price", "").strip()
    qty_raw = request.form.get("sale_quantity", "").strip()
    dur_raw = request.form.get("duration_minutes", "").strip()
    try:
        discount_pct = float(pct_raw) if pct_raw else 20.0
        new_price = float(price_raw) if price_raw else None
        sale_qty = int(qty_raw) if qty_raw else 20
        duration_min = int(dur_raw) if dur_raw else 30
    except ValueError:
        return redirect(request.referrer or url_for("admin_panel"))
    sale_qty = max(1, min(10000, sale_qty))
    duration_min = max(1, min(10080, duration_min))
    catalog.apply_discount(
        product_id,
        discount_percent=discount_pct,
        new_price=new_price,
        sale_quantity=sale_qty,
        duration_minutes=duration_min,
    )
    return redirect(request.referrer or url_for("admin_panel"))


@app.route("/admin/buy/<int:product_id>", methods=["POST"])
def admin_buy(product_id: int):
    catalog.record_sale_purchase(product_id, qty=1)
    return redirect(request.referrer or url_for("admin_panel"))


@app.route("/admin/restore/<int:product_id>", methods=["POST"])
def admin_restore(product_id: int):
    catalog.restore_price(product_id)
    return redirect(request.referrer or url_for("admin_panel"))


@app.route("/api/products")
def api_list_products():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    platform = request.args.get("platform", "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(1000, max(1, request.args.get("per_page", 50, type=int)))
    products, total = catalog.list_products(
        q=q, category=category, platform=platform, page=page, per_page=per_page
    )
    return jsonify(
        {
            "total": total,
            "page": page,
            "per_page": per_page,
            "items": [p.to_dict() for p in products],
        }
    )


@app.route("/api/products/<int:product_id>")
def api_get_product(product_id: int):
    product = catalog.get(product_id)
    if not product:
        return jsonify({"error": "Không tìm thấy sản phẩm"}), 404
    return jsonify(product.to_dict())


@app.route("/api/products/changes")
def api_product_changes():
    since = request.args.get("since", "").strip() or None
    changed = catalog.get_changes(since_iso=since)
    return jsonify(
        {
            "server_time": datetime.now(timezone.utc).isoformat(),
            "count": len(changed),
            "items": [p.to_dict() for p in changed],
        }
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=False)
