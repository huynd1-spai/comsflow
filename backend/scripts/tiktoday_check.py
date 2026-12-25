"""Try the TikToday connection and see how its orders fit the production catalogue. Reads only; writes nothing.

    uv run python scripts/tiktoday_check.py                 # linked shops, then 3 days of orders per shop
    uv run python scripts/tiktoday_check.py --days 7
    uv run python scripts/tiktoday_check.py --link          # print the one-time link the shop owner opens

The key is read from TIKTODAY_API_KEY in backend/.env. No buyer data is printed or stored.
"""
import argparse
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_session_factory  # noqa: E402
from app.engines import production_sales as sales  # noqa: E402
from app.models_production import Variant  # noqa: E402
from app.services import tiktoday  # noqa: E402
from app.services.production_imports import get_color_maps  # noqa: E402


def catalogue() -> tuple[set, dict]:
    """(code, colour, size) of every production SKU, and the colour spellings kept in the settings."""
    try:
        with get_session_factory()() as db:
            found = db.execute(select(Variant.workspace_id, Variant.product_code, Variant.color, Variant.size)).all()
            maps = get_color_maps(db, found[0].workspace_id) if found else sales.DEFAULT_COLOR_MAPS
            return {(v.product_code, sales.compact_key(v.color), v.size) for v in found}, maps
    except Exception as e:  # the connection check is still useful without a database
        print(f"  (không đọc được danh mục trong database: {type(e).__name__})")
        return set(), sales.DEFAULT_COLOR_MAPS


def report(records: list[dict], known: set, maps: dict) -> None:
    units: Counter = Counter()
    sold: Counter = Counter()
    unclear: Counter = Counter()
    for n, rec in enumerate(records):
        try:
            row = sales.parse_sales_row(rec, str(n), maps)
        except ValueError:
            units["lỗi"] += 1
            continue
        units[row["kind"]] += row["qty"]
        if row["kind"] == "single" and row["qty"]:
            sold[(row["sku"], row["color"], row["size"])] += row["qty"]
        elif row["kind"] in ("unknown", "combo"):
            unclear[(str(rec.get("Seller SKU") or "—"), row["variation"])] += row["qty"]
    inside = sum(q for (code, color, size), q in sold.items() if (code, sales.compact_key(color), size) in known)
    print(f"  Số sản phẩm: {units['single']} đọc được mã/màu/size · {units['combo']} combo · {units['unknown']} thiếu thông tin · "
          f"{units['excluded']} hủy/chưa trả tiền" + (f" · {units['lỗi']} dòng lỗi" if units["lỗi"] else ""))
    print(f"  Khớp danh mục sản xuất: {inside}/{units['single']}")
    for (code, color, size), q in sold.most_common(15):
        mark = "" if (code, sales.compact_key(color), size) in known else "   <- chưa có trong danh mục"
        print(f"    {q:>5}  {code} · {color} · {size}{mark}")
    if unclear:
        print("  Cách ghi chưa đọc được (Seller SKU | phân loại):")
        for (seller, variation), q in unclear.most_common(8):
            print(f"    {q:>5}  {seller} | {variation}")


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--days", type=int, default=3)
    args.add_argument("--link", action="store_true")
    opts = args.parse_args()
    s = get_settings()
    try:
        client = tiktoday.Client(s.tiktoday_api_key, s.tiktoday_url)
        if opts.link:
            print("Chủ shop mở địa chỉ này để cấp quyền (dùng 1 lần, hết hạn sau 24 giờ):")
            print(client.link()["authorize_url"])
            return 0
        shops = client.shops()
        print(f"Kết nối được. Số shop đã liên kết: {len(shops)}")
        if not shops:
            print("Chưa có shop nào. Chạy lại với --link để lấy địa chỉ cấp quyền.")
            return 0
        until = datetime.now(tiktoday.VN_TZ)
        since = (until - timedelta(days=max(1, min(opts.days, 31)) - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        known, maps = catalogue()
        for shop in shops:
            print(f"\nShop {shop['shop_name'] or shop['shop_id']} ({shop['region']}) · đơn tạo từ {since:%d/%m} đến nay")
            orders, complete = client.orders(shop["shop_id"], since, until)
            print(f"  {len(orders)} đơn" + ("" if complete else " (mới đọc một phần: dừng ở giới hạn số trang)"))
            report(tiktoday.sales_records(orders), known, maps)
        if client.quota_left is not None:
            print(f"\nHạn mức còn lại: {client.quota_left}")
        return 0
    except tiktoday.TikTodayError as e:
        print(f"Lỗi: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
