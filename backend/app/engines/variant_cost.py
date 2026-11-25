"""COGS resolution by sale unit (SRS FR-COST-01..04, BR-03).

A *cost structure* belongs to one parent code (e.g. MIU25, MIU68) and lists the sale units
("variants") a customer can buy: a set, a single shirt, a single pair of trousers, a 2-shirt combo...

Rules kept from the baseline:
* Every SKU text must match exactly ONE variant, otherwise the line is flagged for review.
* ``sale-unit`` variants price the whole sale unit (a set is 49.000 + 66.000 = 115.000).
* ``sku-shirts`` variants hold a price for ONE shirt and multiply by the shirt count read from the
  SKU text (1..20). The purchased quantity is multiplied exactly once, afterwards.
* Old MIU68 colour/size names (no sleeve marker, no explicit key) keep the historical 34.000/shirt.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from .common import norm

MAX_PRICE = 100_000_000
MAX_VARIANTS = 30
QUANTITY_MODES = ("sale-unit", "sku-shirts")
PRICE_MODES = ("fixed", "components")

# ---------------------------------------------------------------- shirt count in SKU text

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("keyword", re.compile(r"\b(?:COMBO|SET|BO|PACK)\s*[_:.\-]?\s*(\d{1,2})(?:\s*(?:A[O0]|CAI|SP|SAN PHAM|PCS?))?\b")),
    ("number-shirt", re.compile(r"(?:^|[^A-Z0-9])(\d{1,2})\s*A[O0](?=$|[^A-Z0-9])")),
    ("x-number-shirt", re.compile(r"(?:^|[^A-Z0-9])X\s*(\d{1,2})\s*A[O0](?=$|[^A-Z0-9])")),
    ("shirt-x-number", re.compile(r"(?:^|[^A-Z0-9])A[O0]\s*X\s*(\d{1,2})(?=$|[^A-Z0-9])")),
    ("number-pcs", re.compile(r"(?:^|[^A-Z0-9])(\d{1,2})\s*(?:PCS?|CAI)(?=$|[^A-Z0-9])")),
]
_WORD_NUMS = {"MOT": 1, "HAI": 2, "BA": 3, "BON": 4, "NAM": 5, "SAU": 6, "BAY": 7, "TAM": 8, "CHIN": 9, "MUOI": 10}
_WORD_RE = re.compile(r"\b(MOT|HAI|BA|BON|NAM|SAU|BAY|TAM|CHIN|MUOI)\s+A[O0]\b")
_SUSPICIOUS = [
    re.compile(r"\b(?:COMBO|SET|BO|PACK)\b"),
    re.compile(r"(?:^|[^A-Z0-9])(?:[2-9]|1\d|20)\s*A[O0](?=$|[^A-Z0-9])"),
    re.compile(r"A[O0]\s*X"),
]


def _qty_norm(s: Any) -> str:
    t = norm(s)
    t = re.sub(r"[×✕✖]", "X", t)
    t = re.sub(r"[‐‑‒–—]", "-", t)
    return t


def bundle_qty_info(sku: Any) -> dict:
    """How many shirts does this SKU text say one sale unit contains?

    Returns {qty, matched, match_type, suspicious, conflict, normalized}. ``conflict`` is True when
    the text yields two different counts (e.g. '2 Áo ... Combo 3'): never guess, flag for review.
    """
    s = _qty_norm(sku)
    found: list[tuple[str, int]] = []
    for kind, rx in _PATTERNS:
        for m in rx.finditer(s):
            n = int(m.group(1))
            if 1 <= n <= 20:
                found.append((kind, n))
    wm = _WORD_RE.search(s)
    if wm:
        found.append(("word-shirt", _WORD_NUMS[wm.group(1)]))
    distinct = {n for _, n in found}
    if len(distinct) > 1:
        return {"qty": 1, "matched": False, "match_type": "conflict", "suspicious": True, "conflict": True, "normalized": s}
    if found:
        kind, n = found[0]
        return {"qty": n, "matched": True, "match_type": kind, "suspicious": False, "conflict": False, "normalized": s}
    suspicious = any(rx.search(s) for rx in _SUSPICIOUS)
    return {"qty": 1, "matched": False, "match_type": "single", "suspicious": suspicious, "conflict": False, "normalized": s}


def bundle_qty(sku: Any) -> int:
    return int(bundle_qty_info(sku)["qty"])


# ---------------------------------------------------------------- structure validation


def _alias_key(a: Any) -> str:
    return norm(a)


def validate_structure(structure: dict) -> list[str]:
    """Return a list of human-readable problems; empty means the structure may be saved."""
    errs: list[str] = []
    variants = structure.get("variants") or []
    if not (1 <= len(variants) <= MAX_VARIANTS):
        errs.append(f"Cần từ 1 đến {MAX_VARIANTS} phân loại.")
        return errs
    keys: dict[str, dict] = {}
    for v in variants:
        k = str(v.get("key") or "").strip()
        if not k:
            errs.append("Phân loại thiếu khóa (key).")
            continue
        if norm(k) in keys:
            errs.append(f"Khóa phân loại bị trùng: {k}.")
        keys[norm(k)] = v
    seen_alias: dict[str, str] = {}
    for v in variants:
        k = str(v.get("key") or "")
        aliases = [a for a in (v.get("aliases") or []) if str(a).strip()]
        if not (1 <= len(aliases) <= 20):
            errs.append(f"{k}: cần từ 1 đến 20 từ khóa nhận diện.")
        local: set[str] = set()
        for a in aliases:
            na = _alias_key(a)
            if na in local:
                errs.append(f"{k}: từ khóa lặp sau chuẩn hóa: {a}.")
            local.add(na)
            if na in seen_alias and seen_alias[na] != k:
                errs.append(f"Từ khóa '{a}' trùng giữa {seen_alias[na]} và {k}.")
            seen_alias.setdefault(na, k)
        mode = v.get("quantity_mode") or "sale-unit"
        if mode not in QUANTITY_MODES:
            errs.append(f"{k}: quantity_mode không hợp lệ.")
        pm = v.get("price_mode") or "fixed"
        if pm not in PRICE_MODES:
            errs.append(f"{k}: price_mode không hợp lệ.")
        if mode == "sku-shirts":
            if pm != "fixed":
                errs.append(f"{k}: sku-shirts chỉ dùng giá cố định của một áo.")
            if int(v.get("pants") or 0) or int(v.get("other") or 0):
                errs.append(f"{k}: sku-shirts không kèm quần hoặc món khác.")
    # components: references + cycles
    for v in variants:
        if (v.get("price_mode") or "fixed") != "components":
            continue
        k = str(v.get("key"))
        comps = v.get("components") or []
        if not comps:
            errs.append(f"{k}: thiếu thành phần.")
        for c in comps:
            ck = norm(c.get("key"))
            q = c.get("qty", 1)
            if ck not in keys:
                errs.append(f"{k}: thành phần '{c.get('key')}' không tồn tại.")
            if not isinstance(q, int) or not (1 <= q <= 20):
                errs.append(f"{k}: lượng thành phần phải là số nguyên 1..20.")
    if not errs:
        for v in variants:
            try:
                _price_and_counts(v, keys, ())
            except ValueError as e:
                errs.append(str(e))
    return errs


def _price_and_counts(v: dict, by_key: dict[str, dict], stack: tuple[str, ...]) -> tuple[int, int, int, int]:
    """(price, shirts, pants, other) for one sale unit of variant ``v`` (components expanded)."""
    k = str(v.get("key"))
    if norm(k) in stack:
        raise ValueError(f"{k}: thành phần bị vòng lặp.")
    if (v.get("price_mode") or "fixed") == "components":
        price = shirts = pants = other = 0
        for c in v.get("components") or []:
            child = by_key.get(norm(c.get("key")))
            if child is None:
                raise ValueError(f"{k}: thiếu thành phần '{c.get('key')}'.")
            q = int(c.get("qty", 1))
            p, s, pa, o = _price_and_counts(child, by_key, stack + (norm(k),))
            price += p * q
            shirts += s * q
            pants += pa * q
            other += o * q
    else:
        price = int(v.get("amount") or 0)
        shirts = int(v.get("shirts") or 0)
        pants = int(v.get("pants") or 0)
        other = int(v.get("other") or 0)
    mode = v.get("quantity_mode") or "sale-unit"
    if mode == "sku-shirts":
        shirts = max(shirts, 1)  # per-shirt price; the real count comes from the SKU text
    if not (0 < price <= MAX_PRICE):
        raise ValueError(f"{k}: giá phải là VND nguyên dương và không quá {MAX_PRICE:,}.")
    if not (1 <= shirts + pants + other <= 20):
        raise ValueError(f"{k}: số món hiệu lực phải từ 1 đến 20.")
    return price, shirts, pants, other


# ---------------------------------------------------------------- resolution

DEFAULT_LEGACY_WORDS = {
    # colours seen on old MIU68 names + sizes; anything else is a "strange name" and is not inherited
    "DEN", "TRANG", "XAM", "BE", "NAU", "XANH", "HONG", "DO", "VANG", "TIM", "CAM", "KEM", "REU", "GHI",
    "NAVY", "RIEU", "LA", "DUONG", "NHAT", "DAM", "TIEU", "S", "M", "L", "XL", "XXL", "2XL", "3XL", "4XL",
    "FREESIZE", "FREE", "SIZE", "AO", "COMBO", "KG", "VA", "VOI", "MAU",
}
_WEIGHT = re.compile(r"^\d{1,3}(?:KG)?$")


def _legacy_eligible(s: str, policy: dict) -> bool:
    allowed = DEFAULT_LEGACY_WORDS | {norm(w) for w in (policy.get("allowed_words") or [])}
    toks = re.findall(r"[A-Z0-9]+", s)
    if not toks:
        return False
    return all(t in allowed or _WEIGHT.fullmatch(t) for t in toks)


def _word_in(alias_norm: str, text: str) -> bool:
    return re.search(rf"(?<![A-Z0-9]){re.escape(alias_norm)}(?![A-Z0-9])", text) is not None


def resolve(structure: Optional[dict], sku_text: Any, quantity: int = 1, parent_code: str = "") -> dict:
    """Resolve the COGS of ``quantity`` sale units described by ``sku_text``.

    Result keys: status ('ok'|'review'), reason, variant_key, policy, unit_cost (per sale unit),
    total_cost (quantity x unit_cost), shirts/pants/other (TOTAL for the line, quantity applied once).
    """
    quantity = max(0, int(quantity or 0))

    def review(reason: str, **extra: Any) -> dict:
        return {"status": "review", "reason": reason, "variant_key": None, "policy": None, "unit_cost": None,
                "total_cost": None, "shirts": 0, "pants": 0, "other": 0, "parent": parent_code, **extra}

    if not structure:
        return review("Chưa có cấu trúc giá vốn cho mã này.")
    variants = structure.get("variants") or []
    by_key = {norm(v.get("key")): v for v in variants}
    s = norm(sku_text)

    explicit = [v for v in variants if _word_in(norm(v.get("key")), s)]
    candidates = explicit
    if not candidates:
        candidates = [v for v in variants if any(_word_in(norm(a), s) for a in (v.get("aliases") or []) if str(a).strip())]
    if len(candidates) > 1:
        return review("Khớp nhiều quy tắc: " + ", ".join(str(v.get("key")) for v in candidates))

    policy_used = None
    if len(candidates) == 1:
        v = candidates[0]
        try:
            price, shirts, pants, other = _price_and_counts(v, by_key, ())
        except ValueError as e:
            return review(str(e))
        mode = v.get("quantity_mode") or "sale-unit"
        variant_key = str(v.get("key"))
    else:
        lp = structure.get("legacy_policy") or {}
        if lp.get("enabled") and _legacy_eligible(s, lp):
            price, shirts, pants, other = int(lp.get("price_per_shirt") or 0), 1, 0, 0
            mode = "sku-shirts"
            variant_key = str(lp.get("variant_key") or "LEGACY")
            policy_used = "legacy-per-shirt"
        else:
            return review("Không khớp quy tắc nào; cần kiểm tra tên phân loại.")

    if mode == "sku-shirts":
        info = bundle_qty_info(s)
        if info["conflict"]:
            return review("Số áo trong SKU mâu thuẫn; không tự chọn.")
        if info["suspicious"] and not info["matched"]:
            return review("SKU có dấu hiệu combo nhưng chưa đọc được số áo.")
        n = info["qty"]
        unit_cost = price * n
        shirts = n
    else:
        unit_cost = price
    return {
        "status": "ok", "reason": "", "variant_key": variant_key, "policy": policy_used, "parent": parent_code,
        "unit_cost": unit_cost, "total_cost": unit_cost * quantity,
        "shirts": shirts * quantity, "pants": pants * quantity, "other": other * quantity,
        "shirts_per_unit": shirts, "pants_per_unit": pants, "other_per_unit": other,
    }


# ---------------------------------------------------------------- resolvers used by the P&L engines

CostResolver = Callable[[str, str, int], dict]

_FAMILY = re.compile(r"\b(?:MIU|MAN)\d+\b")
_CODE2 = re.compile(r"(?:MIU|MAN)\d{2,6}")


def family_from_title(title: str) -> str:
    codes = _FAMILY.findall(str(title or "").upper())
    return codes[-1] if codes else ""


def make_cost_map(rows: list[tuple[str, float]]) -> dict[str, dict]:
    """Legacy flat cost table: {norm(key): {key, cost}} plus the MIU/MAN prefix alias."""
    out: dict[str, dict] = {}
    for key, cost in rows:
        out[norm(key)] = {"key": key, "cost": float(cost)}
        m = re.match(r"^(MIU\d+|MAN\d+)", str(key).upper())
        if m and m.group(1) not in ("MIU22", "MIU23"):
            out[norm(m.group(1))] = {"key": key, "cost": float(cost)}
    return out


def legacy_unit_cost(cost_map: dict[str, dict], product_name: str, sku_name: str) -> dict:
    """Port of resolveCost() from the legacy TikTok engine (per-shirt cost by product family)."""
    title = str(product_name or "").upper()
    sku_n = norm(sku_name)
    family = family_from_title(title)
    lookup, reason = family, ""
    if family == "MIU2322":
        if "MIU22" in sku_n or "CO MUT" in sku_n:
            lookup = "MIU22 - CÓ MÚT"
        elif "MIU23" in sku_n or "KHONG MUT" in sku_n:
            lookup = "MIU23 - KHÔNG MÚT"
        else:
            reason = "MIU2322 không xác định Có mút/Không mút"
    elif family == "MAN8688":
        if "SIZE NAM" in sku_n:
            lookup = "MAN88"
        elif "SIZE NU" in sku_n:
            lookup = "MAN86"
        else:
            reason = "MAN8688 không xác định size Nam/Nữ"
    hit = cost_map.get(norm(lookup))
    if not family:
        reason = "Không nhận diện được mã sản phẩm trong tên"
    if not hit and not reason:
        reason = f"Chưa có cost cho {lookup}"
    return {
        "family": family or "UNKNOWN",
        "cost_key": (hit or {}).get("key") or lookup or "UNKNOWN",
        "unit_cost": (hit or {}).get("cost"),
        "reason": reason,
    }


def make_resolver(cost_map: dict[str, dict], structures: dict[str, dict]) -> CostResolver:
    """Build the resolver the TikTok/Shopee engines call for every order line.

    Structures (keyed by parent code, e.g. 'MIU25') win over the flat cost table.
    Signature: resolver(product_title, sku_text, line_qty) -> dict with
    family, cost_key, status, reason, unit_cost, cogs, shirts, pants, other, bundle_qty.
    """
    struct_by_norm = {norm(k): v for k, v in (structures or {}).items()}

    def resolver(product: str, sku: str, line_qty: int) -> dict:
        family = family_from_title(product) or (_CODE2.findall(str(sku or "").upper()) or [""])[-1]
        st = struct_by_norm.get(norm(family)) if family else None
        if st is not None:
            r = resolve(st, sku, line_qty, parent_code=family)
            if r["status"] == "ok":
                return {"family": family, "cost_key": r["variant_key"], "status": "ok", "reason": "",
                        "unit_cost": r["unit_cost"], "cogs": r["total_cost"], "shirts": r["shirts"],
                        "pants": r["pants"], "other": r["other"], "bundle_qty": r["shirts_per_unit"] or 1,
                        "source": "structure"}
            return {"family": family, "cost_key": family, "status": "review", "reason": r["reason"],
                    "unit_cost": None, "cogs": 0.0, "shirts": 0, "pants": 0, "other": 0, "bundle_qty": 1,
                    "source": "structure"}
        legacy = legacy_unit_cost(cost_map, product, sku)
        info = bundle_qty_info(sku)
        qty = info["qty"]
        shirts = line_qty * qty
        if legacy["unit_cost"] is None:
            return {"family": legacy["family"], "cost_key": legacy["cost_key"], "status": "missing",
                    "reason": legacy["reason"], "unit_cost": None, "cogs": 0.0, "shirts": shirts, "pants": 0,
                    "other": 0, "bundle_qty": qty, "bundle": info, "source": "legacy"}
        return {"family": legacy["family"], "cost_key": legacy["cost_key"], "status": "ok", "reason": "",
                "unit_cost": legacy["unit_cost"], "cogs": legacy["unit_cost"] * shirts, "shirts": shirts,
                "pants": 0, "other": 0, "bundle_qty": qty, "bundle": info, "source": "legacy"}

    return resolver
