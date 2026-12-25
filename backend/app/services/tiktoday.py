"""Read-only client for TikToday (openapi.tiktoday.vn), a third-party service in front of TikTok Shop.

Orders are turned into the same rows as the TikTok order export, so the production sales import can read them.
Buyer data (name, phone, address, messages) is never picked up: only the columns below leave this module.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

import httpx
from fastapi import HTTPException

from ..core.config import get_settings
from ..engines import production_sales as sales

VN_TZ = timezone(timedelta(hours=7))
PAGE_SIZE = 100
_CANCELLED_UNIT = "CANCELLED"
RATE_LIMIT_TRIES = 4


class TikTodayError(Exception):
    pass


def _retry_after(res: httpx.Response) -> float | None:
    """Seconds to wait when the refusal is about speed (not about quota), else None."""
    if res.status_code != 429:
        return None
    try:
        if res.json().get("code") != "RATE_LIMITED":
            return None
        return min(float(res.headers.get("Retry-After", "1")), 30.0)
    except (ValueError, AttributeError):
        return None


class Client:
    def __init__(self, key: str, base_url: str, http: httpx.Client | None = None):
        if not key:
            raise TikTodayError("Chưa có key: thêm TIKTODAY_API_KEY vào backend/.env.")
        self._http = http or httpx.Client(timeout=30.0)
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {key}"}
        self.quota_left: str | None = None

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        for attempt in range(1, RATE_LIMIT_TRIES + 1):
            try:
                res = self._http.request(method, f"{self._base}{path}", headers=self._headers, **kw)
            except httpx.HTTPError as e:
                raise TikTodayError(f"Không kết nối được TikToday ({type(e).__name__}).") from None
            wait = _retry_after(res)
            if wait is None or attempt == RATE_LIMIT_TRIES:
                break
            time.sleep(wait)  # sent too fast: a long sync reads many pages, and a refused one costs no quota
        self.quota_left = res.headers.get("X-Quota-Remaining", self.quota_left)
        try:
            body = res.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):  # the gateway answers with an HTML page when the key header is missing or blocked
            raise TikTodayError(f"TikToday trả lỗi {res.status_code} không kèm dữ liệu (thiếu key hoặc bị chặn).")
        if res.status_code != 200 or body.get("code") != "OK":
            data = body.get("data")
            reason = data.get("reason") if isinstance(data, dict) else None
            raise TikTodayError(" · ".join(str(x) for x in (res.status_code, body.get("code"), reason, body.get("message"), body.get("request_id")) if x))
        return body.get("data")

    def shops(self) -> list[dict]:
        return [{"shop_id": str(s.get("shop_id", "")), "shop_name": s.get("shop_name") or "", "region": s.get("region") or "",
                 "connected_at": s.get("connected_at") or ""} for s in self._call("GET", "/shop/v1/shops") or []]

    def link(self) -> dict:
        """One-time address the shop owner opens to let TikToday read the shop (valid 24 hours)."""
        made = self._call("POST", "/shop/v1/links") or {}
        return {"authorize_url": made.get("authorize_url") or "", "expires_at": made.get("expires_at") or ""}

    def products(self, shop_id: str) -> dict:
        return self._call("POST", f"/shop/v1/shops/{shop_id}/products/search", params={"page_size": PAGE_SIZE}, json={}) or {}

    def product(self, shop_id: str, product_id: str) -> dict:
        """One product with its colours and sizes (the search result does not carry them)."""
        return self._call("GET", f"/shop/v1/shops/{shop_id}/products/{product_id}") or {}

    def statements(self, shop_id: str) -> dict:
        return self._call("GET", f"/shop/v1/shops/{shop_id}/finance/statements",
                          params={"sort_field": "statement_time", "sort_order": "DESC", "page_size": PAGE_SIZE}) or {}

    def statement_transactions(self, shop_id: str, statement_id: str) -> dict:
        return self._call("GET", f"/shop/v1/shops/{shop_id}/finance/statements/{statement_id}/transactions",
                          params={"sort_field": "order_create_time", "page_size": PAGE_SIZE}) or {}

    def unsettled(self, shop_id: str) -> dict:
        return self._call("GET", f"/shop/v1/shops/{shop_id}/finance/unsettled",
                          params={"sort_field": "order_create_time", "sort_order": "DESC", "page_size": PAGE_SIZE}) or {}

    def orders(self, shop_id: str, since: datetime, until: datetime, max_pages: int = 20) -> tuple[list[dict], bool]:
        """Orders created in [since, until). The flag is False when ``max_pages`` stopped the reading early."""
        out: list[dict] = []
        token = ""
        for _ in range(max_pages):
            data = self._call("POST", f"/shop/v1/shops/{shop_id}/orders/search",
                              params={"page_size": PAGE_SIZE, **({"page_token": token} if token else {})},
                              json={"create_time_ge": int(since.timestamp()), "create_time_lt": int(until.timestamp())}) or {}
            out += data.get("orders") or []
            token = data.get("next_page_token") or ""
            if not token:
                return out, True
        return out, False


def sales_records(orders: list[dict]) -> list[dict]:
    """One record per order and SKU, with the column names of the TikTok export. The API lists one line item per unit
    (no quantity field is documented), so units are counted; a ``quantity`` field is honoured if one appears."""
    rows: dict[tuple[str, str], dict] = {}
    for o in orders:
        created = o.get("create_time")
        day = datetime.fromtimestamp(int(created), VN_TZ).date().isoformat() if created else ""
        for item in o.get("line_items") or []:
            key = (str(o.get("id", "")), str(item.get("sku_id") or item.get("id") or ""))
            row = rows.setdefault(key, {
                "Order ID": key[0], "SKU ID": key[1], "Product ID": str(item.get("product_id") or ""), "Order Status": str(o.get("status") or ""), "Created Time": day,
                "Seller SKU": item.get("seller_sku") or "", "Product Name": item.get("product_name") or "",
                "Variation": item.get("sku_name") or "", "Quantity": 0, "Sku Quantity of return": 0,
                "Cancelation/Return Type": "",
            })
            units = int(item.get("quantity") or 1)
            row["Quantity"] += units
            if _CANCELLED_UNIT in (item.get("display_status"), item.get("package_status")):
                row["Sku Quantity of return"] += units
    for row in rows.values():
        if row["Sku Quantity of return"] == row["Quantity"]:
            row["Cancelation/Return Type"] = "Cancel"
    return list(rows.values())


def preview_rows(orders: list[dict], color_maps: dict, known: set[tuple[str, str, str]], mapping: dict[str, str] | None = None) -> list[dict]:
    """The same records read with the sales-import rules, for looking at only. ``known`` holds (code, colour key, size);
    ``mapping`` names the internal code of a TikTok product and wins over what its title or Seller SKU says."""
    out = []
    for n, rec in enumerate(sales_records(orders)):
        try:
            row = sales.parse_sales_row(rec, str(n), color_maps, (mapping or {}).get(rec["Product ID"], ""))
        except ValueError as e:
            row = {"date": rec["Created Time"], "sku": "", "color": "", "size": "", "qty": rec["Quantity"], "kind": "unknown", "reason": str(e)}
        out.append({
            "order_id": rec["Order ID"], "date": row["date"], "status": rec["Order Status"], "product_name": rec["Product Name"],
            "variation": rec["Variation"], "seller_sku": rec["Seller SKU"], "code": row["sku"], "color": row["color"], "size": row["size"],
            "qty": row["qty"], "kind": row["kind"], "reason": row["reason"],
            "in_catalogue": row["kind"] == "single" and (row["sku"], sales.compact_key(row["color"]), row["size"]) in known,
        })
    return sorted(out, key=lambda r: (r["date"], r["order_id"]), reverse=True)


@contextmanager
def connect() -> Iterator[Client]:
    """A client with the server's key; TikToday's refusals reach the screen as a readable message."""
    settings = get_settings()
    try:
        with httpx.Client(timeout=30.0) as http:
            yield Client(settings.tiktoday_api_key, settings.tiktoday_url, http)
    except TikTodayError as e:
        raise HTTPException(422, {"message": str(e), "errors": []}) from None


# ---------------------------------------------------------------- what the screens show (listed fields only)

def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _day(ts: Any) -> str:
    return datetime.fromtimestamp(int(ts), VN_TZ).date().isoformat() if ts else ""


def _stock(sku: dict) -> int | None:
    if "inventory" not in sku:
        return None
    return sum(int(i.get("quantity") or 0) for i in sku.get("inventory") or [])


def _price(sku: dict) -> float:
    price = sku.get("price") or {}
    return _num(price.get("sale_price") or price.get("tax_exclusive_price"))


def _code(product: dict) -> str:
    seller = next((s.get("seller_sku") for s in product.get("skus") or [] if s.get("seller_sku")), "")
    code = sales.order_code(product.get("title") or "", seller)
    return "" if code == sales.UNKNOWN_CODE else code


def product_rows(products: list[dict], codes: set[str], mapping: dict[str, str] | None = None) -> list[dict]:
    out = []
    for p in products:
        skus = p.get("skus") or []
        prices = [x for x in map(_price, skus) if x]
        stocks = [x for x in map(_stock, skus) if x is not None]
        read, chosen = _code(p), (mapping or {}).get(str(p.get("id", "")), "")
        code = chosen or read
        out.append({"chosen": chosen, "read_code": read, "id": str(p.get("id", "")), "title": p.get("title") or "", "status": p.get("status") or "", "skus": len(skus),
                    "seller_skus": sum(1 for s in skus if s.get("seller_sku")), "stock": sum(stocks) if stocks else None,
                    "price_min": min(prices, default=0), "price_max": max(prices, default=0), "code": code, "in_catalogue": code in codes})
    return out


def variant_rows(product: dict, color_maps: dict, known: set[tuple[str, str, str]], mapping: dict[str, str] | None = None) -> list[dict]:
    """Colour and size of every SKU, spelled the way the sales import reads an order's variation."""
    code, out = (mapping or {}).get(str(product.get("id", "")), "") or _code(product), []
    for s in product.get("skus") or []:
        attrs = {sales.compact_key(a.get("name")): a.get("value_name") or "" for a in s.get("sales_attributes") or []}
        color = attrs.get("mausac") or attrs.get("color") or ""
        size = attrs.get("kichco") or attrs.get("kichthuoc") or attrs.get("size") or ""
        if size:
            color, size = sales.classify_variation(code, f"{color}, {size}", color_maps)
        out.append({"color": color, "size": size, "seller_sku": s.get("seller_sku") or "", "price": _price(s), "stock": _stock(s),
                    "in_catalogue": (code, sales.compact_key(color), size) in known})
    return out


FEE_LABELS = {
    "platform_commission_amount": "Hoa hồng sàn", "transaction_fee_amount": "Phí giao dịch", "vn_fix_infrastructure_fee": "Phí hạ tầng",
    "affiliate_commission_amount": "Hoa hồng affiliate", "affiliate_ads_commission_amount": "Hoa hồng quảng cáo affiliate",
    "affiliate_partner_commission_amount": "Hoa hồng đối tác affiliate",
}


def _amounts(row: dict) -> dict:
    return {"revenue": _num(row.get("revenue_amount")), "shipping": _num(row.get("shipping_cost_amount")),
            "adjustment": _num(row.get("adjustment_amount")), "settlement": _num(row.get("settlement_amount"))}


def statement_rows(data: dict) -> list[dict]:
    return [{"id": str(s.get("id", "")), "date": _day(s.get("statement_time")), "fee": _num(s.get("fee_amount")),
             "status": s.get("payment_status") or "", **_amounts(s)} for s in data.get("statements") or []]


def transaction_rows(data: dict) -> list[dict]:
    out = []
    for t in data.get("transactions") or []:
        fees = [{"name": FEE_LABELS.get(k, k), "amount": _num(v)}
                for group in (t.get("fee_tax_breakdown") or {}).values() if isinstance(group, dict)
                for k, v in group.items() if _num(v)]
        out.append({"type": t.get("type") or "", "order_id": str(t.get("order_id") or ""), "date": _day(t.get("order_create_time")),
                    "fee": _num(t.get("fee_tax_amount")), "fees": fees,
                    "seller_discount": _num((t.get("revenue_breakdown") or {}).get("seller_discount_amount")), **_amounts(t)})
    return out


def read_each(shops: list[dict], read) -> list[dict]:
    """``read`` for every shop; one shop that lost its authorisation says so and the others are still shown."""
    out = []
    for shop in shops:
        row = {"id": shop["shop_id"], "name": shop["name"], "region": shop["region"], "error": ""}
        try:
            row.update(read(shop["shop_id"]))
        except TikTodayError as e:
            row["error"] = str(e)
        out.append(row)
    return out


def shop_statements(shops: list[dict]) -> dict:
    with connect() as client:
        def read(shop_id: str) -> dict:
            data = client.statements(shop_id)
            waiting = client.unsettled(shop_id)
            return {"complete": not data.get("next_page_token"), "statements": statement_rows(data),
                    "unsettled": {"count": int(waiting.get("total_count") or 0), "revenue": _num(waiting.get("sum_est_revenue_amount")),
                                  "fee": _num(waiting.get("sum_est_fee_amount")),
                                  "settlement": _num(waiting.get("sum_est_settlement_amount"))}}
        return {"shops": read_each(shops, read), "quota_left": client.quota_left}


def shop_transactions(shop_id: str, statement_id: str) -> dict:
    with connect() as client:
        data = client.statement_transactions(shop_id, statement_id)
        return {"transactions": transaction_rows(data), "complete": not data.get("next_page_token"), "quota_left": client.quota_left}
