"""Core production rules as pure functions (no DB, no I/O): sizes, lifecycle, reorder forecast, order totals and
statuses, order codes, permissions.

These rules reproduce the production app the team already uses. A SKU is product code + colour + size.
"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

# ---------------------------------------------------------------- vocabulary

SIZES = ("S", "M", "L", "XL")
RETIRED_SIZES = ("XS", "2XL", "XXL")
STAGES = ("Mở bán", "Tăng trưởng", "Giảm sút", "Xả kho")
PRIORITIES = ("THƯỜNG", "ƯU TIÊN", "CẤP BÁCH")
GOODS_TYPES = ("In", "Trơn")
STATUSES = ("Nháp", "Đã gửi xưởng", "Đã xác nhận", "Đang sản xuất", "Tạm dừng")  # internal status, free to change
MAX_QTY = 1_000_000
MAX_AMOUNT = 1_000_000_000
MAX_ORDER_LINES = 2000
MAX_BULK = 200

FLAG_LABEL = {"critical": "CẤP BÁCH", "warning": "CẦN GỐI", "ok": "ĐỦ HÀNG", "unknown": "THIẾU DỮ LIỆU", "new": "TEST THỦ CÔNG",
              "clear": "XẢ KHO", "paused": "DỪNG GỐI", "invalid": "SỬA CHÍNH SÁCH", "retired": "SIZE ĐÃ NGỪNG"}

# ---------------------------------------------------------------- Vietnam time (UTC+7, no DST)

VN_TZ = timezone(timedelta(hours=7))


def vn_now() -> datetime:
    return datetime.now(VN_TZ)


def vn_today() -> date:
    return vn_now().date()


def vn_day(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=VN_TZ)
    return value.astimezone(VN_TZ).date()


# ---------------------------------------------------------------- text keys

def nfc(v: Any) -> str:
    return unicodedata.normalize("NFC", str(v if v is not None else ""))


def code_of(v: Any) -> str:
    return nfc(v).strip().upper()


def color_key(v: Any) -> str:
    """Colour identity: case-insensitive, Vietnamese accents are significant ("Đỏ" is not "Đỏ mận")."""
    return nfc(v).strip().lower()


def searchable(v: Any) -> str:
    """Accent-less lower-case text for searching."""
    t = unicodedata.normalize("NFD", str(v if v is not None else ""))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.replace("đ", "d").replace("Đ", "D").lower().strip()


def normalize_label(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", searchable(v)).strip()


# ---------------------------------------------------------------- planning policy & forecast

DEFAULT_POLICY: dict[str, Any] = {"target_days": 5, "lead_days": 3, "safe_days": 0, "include_lead": False, "round_to": 1}
POLICY_LIMITS: dict[str, tuple[int, int]] = {"target_days": (1, 45), "lead_days": (0, 30), "safe_days": (0, 20), "round_to": (1, 1000)}
POLICY_LABEL = {"target_days": "Ngày tồn mục tiêu", "lead_days": "Ngày chờ xưởng", "safe_days": "Ngày tồn an toàn", "round_to": "Bội số đặt hàng"}


# later additions (slide 22): absent means the default, so the earlier five settings keep their meaning
FORMULA_EXTRAS: dict[str, int] = {"moq": 1, "window_days": 2}
WINDOWS = (2, 5)


def policy_errors(p: dict[str, Any]) -> list[str]:
    errs = []
    moq, window = p.get("moq", 1), p.get("window_days", 2)
    if isinstance(moq, bool) or not isinstance(moq, int) or not 1 <= moq <= 100_000:
        errs.append("MOQ phải là số nguyên từ 1 đến 100.000.")
    if window not in WINDOWS:
        errs.append("Nhịp bán chỉ tính theo 2 hoặc 5 ngày.")
    for k, (lo, hi) in POLICY_LIMITS.items():
        v = p.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            errs.append(f"{POLICY_LABEL[k]} phải là số nguyên từ {lo} đến {hi}.")
    if not isinstance(p.get("include_lead"), bool):
        errs.append("Tùy chọn cộng ngày chờ phải là bật hoặc tắt.")
    return errs


def effective_days(p: dict[str, Any]) -> int:
    return p["target_days"] + p["safe_days"] + (p["lead_days"] if p["include_lead"] else 0)


def num_text(v: float | int | None) -> str:
    if v is None:
        return "—"
    if float(v).is_integer():
        return str(int(v))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def forecast(row: dict[str, Any], policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Suggested quantity of one SKU (slide 22). ``row``: size, health, day1, day2, rate5 (None = fewer than five
    complete days), abnormal, manual_rate, stock (None = unknown), inbound (waiting goods with a valid ETA), pilot_qty.
    Only the growth stage is computed automatically; the system never changes a lifecycle stage.

    need = max(0, rate x cover days - stock - valid waiting goods); a positive need is raised to the MOQ and rounded up
    to the lot multiple, a zero need stays zero.
    """
    policy = DEFAULT_POLICY if policy is None else policy
    valid = not policy_errors(policy)
    window_note = ""
    if row.get("abnormal"):
        sale, window = float(row.get("manual_rate") or 0), "manual"
    elif policy.get("window_days", 2) == 5 and row.get("rate5") is not None:
        sale, window = float(row["rate5"]), 5
    else:
        sale, window = (float(row.get("day1") or 0) + float(row.get("day2") or 0)) / 2, 2
        if policy.get("window_days", 2) == 5:
            window_note = "Chưa đủ 5 ngày dữ liệu đầy đủ: đang tính theo 2 ngày, cần kiểm tra."
    stock, inbound = row.get("stock"), row.get("inbound") or 0
    known = stock is not None
    cover = stock / sale if known and sale > 0 else None  # incoming goods are deliberately not part of days of cover
    eff = effective_days(policy) if valid else 0
    out = {"sale": sale, "cover": cover, "effective_days": eff, "need": 0, "raw": 0, "target": 0, "flag": "new",
           "basis": "Không tự gối; nhập SL test", "window": window, "window_note": window_note}

    def done(flag: str, basis: str) -> dict[str, Any]:
        out.update(flag=flag, basis=basis, flag_label=FLAG_LABEL[flag])
        return out

    if row.get("size") not in SIZES:
        return done("retired", "Size đã ngừng kinh doanh")
    if not valid:
        return done("invalid", "Sửa thiết lập ngày / bội số")
    health = row.get("health")
    if health == "Xả kho":
        return done("clear", "DỪNG GỐI: xả tồn")
    if health == "Giảm sút":
        return done("paused", "DỪNG GỐI: bán giảm")
    if health == "Mở bán":
        qty = int(math.floor(row.get("pilot_qty") or 0))
        out["need"] = out["raw"] = qty  # test quantity: stock is not subtracted and it is not rounded to a multiple
        return done("new", f"SL test thủ công: {qty}" if qty else "Không tự gối; nhập SL test")
    if health != "Tăng trưởng":
        return done("unknown", "Chưa chọn vòng đời")
    if not known:
        return done("unknown", "CHƯA NHẬP TỒN")
    if not sale:
        return done("unknown", "Thiếu tốc độ bán chuẩn")
    out["target"] = math.ceil(sale * policy["target_days"])
    out["raw"] = max(0, math.ceil(sale * eff - stock - inbound))
    moq = policy.get("moq", 1)
    out["need"] = math.ceil(max(out["raw"], moq) / policy["round_to"]) * policy["round_to"] if out["raw"] else 0
    if not out["need"]:
        flag = "ok"
    elif cover is not None and cover <= policy["lead_days"] + 2:
        flag = "critical"
    else:
        flag = "warning"
    basis = f"{num_text(sale)} × {eff} − {stock} − {inbound}"
    if moq != 1:
        basis += f" (MOQ {moq})"
    if policy["round_to"] != 1:
        basis += f" (bội {policy['round_to']})"
    return done(flag, basis)


def suggested_priority(flag: str) -> str:
    return "CẤP BÁCH" if flag == "critical" else "THƯỜNG"


def highest_priority(values: Iterable[str]) -> str:
    got = set(values)
    return "CẤP BÁCH" if "CẤP BÁCH" in got else "ƯU TIÊN" if "ƯU TIÊN" in got else "THƯỜNG"


# ---------------------------------------------------------------- order totals & derived delivery status

def totals(lines: Iterable[dict[str, Any]], cancelled: bool, status: str) -> dict[str, Any]:
    """Shortage and surplus are counted per line; a surplus never offsets another SKU's shortage."""
    ls = list(lines)
    placed = sum(x["qty"] for x in ls)
    received = sum(x["received"] for x in ls)
    pending = 0 if cancelled else sum(max(0, x["qty"] - x["received"]) for x in ls)
    excess = sum(max(0, x["received"] - x["qty"]) for x in ls)
    if cancelled:
        delivery = "Đã hủy phần còn lại"
    elif pending == 0:
        delivery = "Đã giao vượt" if excess > 0 else "Đã giao đủ"
    elif received > 0:
        delivery = "Đã giao một phần"
    else:
        delivery = status
    return {"placed": placed, "received": received, "pending": pending, "excess": excess,
            "percent": (received / placed * 100) if placed else 0.0, "delivery_status": delivery}


# ---------------------------------------------------------------- order header validation & codes

def order_header_errors(d: dict[str, Any]) -> list[str]:
    errs = []
    if d.get("code") is not None and not 1 <= len(d["code"].strip()) <= 90:
        errs.append("Mã lệnh dài từ 1 đến 90 ký tự (để trống để sinh tự động).")
    if not 1 <= len((d.get("supplier") or "").strip()) <= 200:
        errs.append("Cần nhập nhà xưởng (tối đa 200 ký tự).")
    if not 1 <= len((d.get("requested_by") or "").strip()) <= 200:
        errs.append("Cần nhập người đặt lệnh.")
    if len(d.get("notes") or "") > 3000:
        errs.append("Ghi chú tối đa 3.000 ký tự.")
    if d.get("status") not in STATUSES:
        errs.append("Trạng thái nội bộ không hợp lệ.")
    return errs


def next_code(prefix: str, existing: Iterable[str], width: int = 2) -> str:
    """PREFIX + running number, one above the highest number ever used with that prefix (case-insensitive)."""
    top, p = 0, prefix.lower()
    for code in existing:
        c = code.lower()
        if c.startswith(p) and c[len(p):].isdigit():
            top = max(top, int(c[len(p):]))
    return f"{prefix}{str(top + 1).zfill(width)}"


def valid_reason(reason: str | None) -> bool:
    return 3 <= len((reason or "").strip()) <= 450


def week_start(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()
