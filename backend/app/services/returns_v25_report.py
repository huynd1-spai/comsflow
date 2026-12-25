"""V25 reporting: the report by V25 date rules, counted in three units, with the manual denominator for the return ratio
(src/reporting-domain.mjs, server/reporting.mjs), the denominators CRUD and the header-strip overview.

``ret2_cases.return_date`` is NOT rewritten. The V25 date is computed per case (``engines.returns_v25.event_date_info``) from
requested_at / cancelled_at / ordered_at and the extras, and exposed as ``report_date``:

* return requests: the time the buyer asked (Time Requested);
* cancelled / failed-delivery orders: Cancelled Time, else the order's Created Time (flag ``fallback`` = true);
* never the upload, import or receipt time. Vietnam time (UTC+7), the end day is included, at most 366 days."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import returns_v25 as rules
from ..models_returns import ReturnCase, ReturnItem
from ..models_returns_v25 import ReturnCaseExtras, ReturnDenominator
from . import returns as svc
from . import returns_v25_core as core
from .returns_v25_access import MASK, can_see_personal

C, E = ReturnCase, ReturnCaseExtras
SOURCE_FILTERS = ("all", "return", "failed", "return_with_goods", "refund_only", "regular_refund", "sample_refund", "redelivered")
SOURCE_LABEL = {"return": "Trả hàng / Hoàn tiền", "failed": "Hủy / Bom còn lại", "redelivered": rules.REDELIVERED,
                "return_with_goods": rules.GROUP_LABEL[rules.RETURN_WITH_GOODS], "refund_only": "Chỉ hoàn tiền (gồm hàng mẫu)",
                "regular_refund": rules.GROUP_LABEL[rules.REGULAR_REFUND], "sample_refund": rules.GROUP_LABEL[rules.SAMPLE_REFUND]}
DATE_RULES = ["Yêu cầu trả hàng / hoàn tiền: theo thời điểm khách gửi yêu cầu (Time Requested), kể cả khiếu nại Shopee.",
              "Đơn hủy / giao thất bại: theo ngày hủy (Cancelled Time); chưa có thì theo ngày tạo đơn và đánh dấu date_fallback = true.",
              "Không dùng ngày tải file, ngày nhập hay ngày nhận kho. Giờ Việt Nam (UTC+7), tính trọn ngày kết thúc, tối đa 366 ngày.",
              "Đếm theo ba đơn vị: dòng SKU, yêu cầu (hồ sơ) và mã đơn hàng khác nhau."]


# ----------------------------------------------------------------------------- the rows the report is made from

def _bounds(a: str, b: str) -> tuple[datetime, datetime]:
    lo = datetime.combine(date.fromisoformat(a) - timedelta(days=1), time.min, tzinfo=rules.VN_TZ)
    hi = datetime.combine(date.fromisoformat(b) + timedelta(days=2), time.min, tzinfo=rules.VN_TZ)
    return lo, hi


def case_rows(db: Session, ws: uuid.UUID, a: str, b: str, *, channel: str = "") -> list[dict]:
    """One dict per case whose V25 date falls in [a, b] (lightweight: columns only, no ORM objects)."""
    lo, hi = _bounds(a, b)
    lines = select(func.count()).where(ReturnItem.case_id == C.id, ReturnItem.active).scalar_subquery()
    stmt = (select(C.id, C.number, C.workflow, C.order_channel, C.order_number, C.external_id, C.requested_at, C.cancelled_at, C.ordered_at,
                   C.return_type, C.refund_only, C.reason_text, C.platform_status, C.has_receipt, C.carrier, C.warehouse_id,
                   E.reporting_date_source, E.logistics_import_group, E.v25_return_sub_type, E.refund_manual_group, E.refund_reason_code,
                   E.refund_manual_reason, E.redelivery_confirmed, E.buyer_username, E.refund_check_status, lines.label("lines"))
            .select_from(C).outerjoin(E, E.case_id == C.id)
            .where(C.workspace_id == ws, ~C.source_inactive,
                   or_(and_(C.requested_at >= lo, C.requested_at < hi), and_(C.cancelled_at >= lo, C.cancelled_at < hi),
                       and_(C.ordered_at >= lo, C.ordered_at < hi))))
    if channel and channel != "all":
        stmt = stmt.where(C.order_channel == channel)
    out = []
    for r in db.execute(stmt).mappings():
        info = rules.event_date_info(workflow=r["workflow"], requested_at=r["requested_at"], cancelled_at=r["cancelled_at"],
                                     ordered_at=r["ordered_at"], date_source=r["reporting_date_source"] or "",
                                     logistics_group=r["logistics_import_group"] or "", sub_type=r["v25_return_sub_type"] or "")
        if not info["day"] or not (a <= info["day"] <= b):
            continue
        refund_only = bool(r["workflow"] == "customer_return" and (r["refund_only"] or rules.is_refund_only_type(r["v25_return_sub_type"])
                                                                     or rules.is_refund_only_type(r["return_type"])))
        group, code, reason = r["refund_manual_group"] or "", r["refund_reason_code"] or "", r["refund_manual_reason"] or ""
        kind = rules.refund_kind(refund_only=refund_only, manual_group=group, manual_valid=rules.manual_is_valid(group, code, reason),
                                 reason=r["reason_text"])
        redelivered = bool(r["redelivery_confirmed"] and not r["has_receipt"])
        out.append({**dict(r), "day": info["day"], "date_source": info["source"], "fallback": info["fallback"], "refund_only": refund_only,
                    "kind": kind if r["workflow"] == "customer_return" else "", "is_return": r["workflow"] == "customer_return",
                    "redelivered": redelivered, "order_key": (r["order_channel"], r["order_number"] or r["external_id"]),
                    "rejected": "reject" in (r["platform_status"] or "").lower()})
    return out


def undated_count(db: Session, ws: uuid.UUID, channel: str = "") -> int:
    where = [C.workspace_id == ws, ~C.source_inactive, C.requested_at.is_(None), C.cancelled_at.is_(None), C.ordered_at.is_(None)]
    if channel and channel != "all":
        where.append(C.order_channel == channel)
    return db.scalar(select(func.count()).select_from(C).where(*where)) or 0


def unit3(rows: list[dict]) -> dict:
    return {"sku_lines": sum(r["lines"] or 0 for r in rows), "cases": len(rows), "orders": len({r["order_key"] for r in rows})}


# ----------------------------------------------------------------------------- denominators

def denominator_dict(d: ReturnDenominator, ctx: Ctx) -> dict:
    personal = can_see_personal(ctx)
    return {"id": str(d.id), "scope_key": d.scope_key if personal or not d.customer_key else MASK, "scope_type": d.scope_type or "shop",
            "channel": rules.channel_of_key(d.scope_key) or (d.sales_channel or "").lower(), "sales_channel": d.sales_channel,
            "from": d.start_date, "to": d.end_date, "total_orders": d.total_orders, "note": d.note, "revision": d.revision,
            "customer_key": (d.customer_key or "") if personal else (MASK if d.customer_key else ""),
            "updated_by_name": d.updated_by_name, "updated_at": svc.iso(d.v25_updated_at),
            "personal_masked": not personal and bool(d.customer_key)}


def find_denominator(db: Session, ws: uuid.UUID, a: str, b: str, channel: str, customer_key: str = "") -> ReturnDenominator | None:
    return db.scalar(select(ReturnDenominator).where(ReturnDenominator.workspace_id == ws,
                                                     ReturnDenominator.scope_key == rules.denominator_key(a, b, customer_key, channel)))


def list_denominators(db: Session, ctx: Ctx, *, a: str = "", b: str = "", channel: str = "") -> list[dict]:
    where = [ReturnDenominator.workspace_id == ctx.workspace_id]
    if a:
        where.append(ReturnDenominator.end_date >= a)
    if b:
        where.append(ReturnDenominator.start_date <= b)
    rows = list(db.scalars(select(ReturnDenominator).where(*where).order_by(ReturnDenominator.start_date.desc(), ReturnDenominator.scope_key)
                           .limit(2000)))
    out = [denominator_dict(d, ctx) for d in rows]
    return [d for d in out if not channel or d["channel"] == channel]


def _scope_args(body: dict) -> tuple[str, str, str, str]:
    a, b = body.get("from") or "", body.get("to") or ""
    err = rules.range_error(a, b, required=True)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    channel = body.get("channel") or "tiktok"
    if channel not in rules.CHANNEL_SCOPES:
        svc.fail("Chọn kênh bán hợp lệ (all, tiktok, shopee, ...).")
    key = str(body.get("customer_key") or "")
    if key and (not key.startswith("username:") or len(key) > 300 or any(ch in key for ch in "*•…")):
        svc.fail("Chỉ lưu mẫu số cho tài khoản khách xác định được từ dữ liệu nguồn.")
    return a, b, channel, key


def _total_orders(body: dict) -> int:
    total = body.get("total_orders")
    if isinstance(total, bool) or not isinstance(total, int) or not 0 <= total <= 100_000_000:
        svc.fail("Tổng đơn phải là số nguyên từ 0 đến 100.000.000.")
    return total


def minimum_orders(db: Session, ws: uuid.UUID, a: str, b: str, channel: str, customer_key: str) -> int:
    """Different return / cancel orders already in the scope: a denominator below it cannot be right."""
    rows = [r for r in case_rows(db, ws, a, b, channel=channel) if not r["redelivered"]]
    if customer_key:
        want = customer_key.removeprefix("username:").removeprefix("shopee:").lower()
        rows = [r for r in rows if (r["buyer_username"] or "").lower() == want]
        if not rows:
            svc.fail("Không tìm thấy tài khoản khách trong kỳ báo cáo này.")
    return len({r["order_key"] for r in rows})


def _check_note(body: dict) -> str:
    note = str(body.get("note") or "").strip()
    if len(note) > 1000:
        svc.fail("Ghi chú tối đa 1.000 ký tự.")
    return note


def denominator_create(db: Session, ctx: Ctx, body: dict) -> dict:
    a, b, channel, key = _scope_args(body)
    if key and not can_see_personal(ctx):
        raise HTTPException(403, "Mẫu số theo tài khoản khách chỉ dành cho Quản lý trở lên.")
    total, note = _total_orders(body), _check_note(body)
    if int(body.get("revision") or 0) != 0:
        raise HTTPException(409, {"message": "Tổng đơn đã được người khác thay đổi. Tải lại báo cáo trước khi lưu."})
    svc.lock_returns(db, ctx.workspace_id)
    if find_denominator(db, ctx.workspace_id, a, b, channel, key):
        raise HTTPException(409, {"message": "Đã có mẫu số cho kỳ và kênh này. Dùng cập nhật (PUT) kèm revision."})
    minimum = minimum_orders(db, ctx.workspace_id, a, b, channel, key)
    if total < minimum:
        svc.fail(f"Tổng đơn không thể nhỏ hơn {minimum} đơn hoàn/hủy khác nhau đã có trong kỳ. Kiểm tra lại cùng khoảng ngày.")
    d = ReturnDenominator(workspace_id=ctx.workspace_id, scope_key=rules.denominator_key(a, b, key, channel), scope_type="customer" if key else "shop",
                          sales_channel=channel, customer_key=key, start_date=a, end_date=b, total_orders=total, note=note, revision=1,
                          updated_by_name=core.actor_name(ctx), v25_updated_at=svc.now())
    db.add(d)
    db.flush()
    core.add_audit(db, ctx, None, "Reporting_Denominators", "denominator_create", {}, {"scope_key": d.scope_key, "total_orders": total, "note": note},
                   subject_key=str(d.id))
    db.commit()
    return denominator_dict(d, ctx)


def _get_denominator(db: Session, ctx: Ctx, did: uuid.UUID) -> ReturnDenominator:
    d = db.get(ReturnDenominator, did, with_for_update=True)
    if d is None or d.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy mẫu số.")
    return d


def denominator_update(db: Session, ctx: Ctx, did: uuid.UUID, body: dict) -> dict:
    svc.lock_returns(db, ctx.workspace_id)
    d = _get_denominator(db, ctx, did)
    if d.customer_key and not can_see_personal(ctx):
        raise HTTPException(403, "Mẫu số theo tài khoản khách chỉ dành cho Quản lý trở lên.")
    if body.get("revision") is None or int(body["revision"]) != d.revision:
        raise HTTPException(409, {"message": "Tổng đơn đã được người khác thay đổi. Tải lại báo cáo trước khi lưu.", "current": denominator_dict(d, ctx)})
    total = _total_orders({"total_orders": body.get("total_orders", d.total_orders)})
    note = _check_note({"note": body.get("note", d.note)})
    channel = rules.channel_of_key(d.scope_key) or "tiktok"
    minimum = minimum_orders(db, ctx.workspace_id, d.start_date, d.end_date, channel, d.customer_key)
    if total < minimum:
        svc.fail(f"Tổng đơn không thể nhỏ hơn {minimum} đơn hoàn/hủy khác nhau đã có trong kỳ. Kiểm tra lại cùng khoảng ngày.")
    before = {"total_orders": d.total_orders, "note": d.note, "revision": d.revision}
    d.total_orders, d.note, d.revision = total, note, d.revision + 1
    d.updated_by_name, d.v25_updated_at = core.actor_name(ctx), svc.now()
    core.add_audit(db, ctx, None, "Reporting_Denominators", "denominator_update", before,
                   {"total_orders": total, "note": note, "revision": d.revision}, subject_key=str(d.id))
    db.commit()
    return denominator_dict(d, ctx)


def denominator_delete(db: Session, ctx: Ctx, did: uuid.UUID, revision: int) -> dict:
    svc.lock_returns(db, ctx.workspace_id)
    d = _get_denominator(db, ctx, did)
    if d.revision != revision:
        raise HTTPException(409, {"message": "Tổng đơn đã được người khác thay đổi. Tải lại báo cáo trước khi xóa.", "current": denominator_dict(d, ctx)})
    core.add_audit(db, ctx, None, "Reporting_Denominators", "denominator_delete",
                   {"scope_key": d.scope_key, "total_orders": d.total_orders, "note": d.note, "revision": d.revision}, {}, subject_key=str(d.id))
    db.delete(d)
    db.commit()
    return {"deleted": True}


# ----------------------------------------------------------------------------- the report

def _in_source(r: dict, source: str) -> bool:
    if source in ("", "all"):
        return True
    return {"return": r["is_return"], "failed": not r["is_return"] and not r["redelivered"],
            "return_with_goods": r["kind"] == rules.RETURN_WITH_GOODS, "refund_only": r["kind"] in (rules.REGULAR_REFUND, rules.SAMPLE_REFUND),
            "regular_refund": r["kind"] == rules.REGULAR_REFUND, "sample_refund": r["kind"] == rules.SAMPLE_REFUND,
            "redelivered": not r["is_return"] and r["redelivered"]}[source]


def counts_of(rows: list[dict]) -> dict:
    """V25 reportCounts in the three units."""
    returns = [r for r in rows if r["is_return"]]
    failed_all = [r for r in rows if not r["is_return"]]
    failed = [r for r in failed_all if not r["redelivered"]]
    active_orders = {r["order_key"] for r in failed}
    redelivered = [r for r in failed_all if r["redelivered"] and r["order_key"] not in active_orders]
    refund = [r for r in returns if r["kind"] in (rules.REGULAR_REFUND, rules.SAMPLE_REFUND)]
    return {"all": unit3(rows), "returns": unit3(returns), "return_with_goods": unit3([r for r in returns if r["kind"] == rules.RETURN_WITH_GOODS]),
            "refund_only": unit3(refund), "regular_refund": unit3([r for r in returns if r["kind"] == rules.REGULAR_REFUND]),
            "sample_refund": unit3([r for r in returns if r["kind"] == rules.SAMPLE_REFUND]), "failed": unit3(failed),
            "redelivered": unit3(redelivered), "observed_failed": unit3(failed_all),
            "failed_created_date": unit3([r for r in failed if r["fallback"]]), "rejected": len([r for r in returns if r["rejected"]]),
            "affected_orders": len({r["order_key"] for r in rows if not r["redelivered"]})}


def build_report(db: Session, ctx: Ctx, a: str, b: str, *, channel: str = "all", source: str = "all", sku: str = "", carrier: str = "") -> dict:
    err = rules.range_error(a, b, required=True)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    if channel not in rules.CHANNEL_SCOPES:
        svc.fail("Chọn kênh bán hợp lệ (all, tiktok, shopee, ...).")
    if source not in SOURCE_FILTERS:
        svc.fail("Nguồn báo cáo không hợp lệ.")
    ws = ctx.workspace_id
    scoped = case_rows(db, ws, a, b, channel=channel)
    if carrier:
        scoped = [r for r in scoped if (r["carrier"] or "") == carrier]
    if sku:
        ids = set(db.scalars(select(ReturnItem.case_id).where(ReturnItem.workspace_id == ws, ReturnItem.active,
                                                              or_(ReturnItem.seller_sku == sku, ReturnItem.product_code == sku))))
        scoped = [r for r in scoped if r["id"] in ids]
    rows = [r for r in scoped if _in_source(r, source)]
    counts = counts_of(rows)
    daily_by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        daily_by[r["day"]].append(r)
    daily, day = [], date.fromisoformat(a)
    while day.isoformat() <= b:
        k = day.isoformat()
        c = counts_of(daily_by.get(k, []))
        daily.append({"day": k, "returns": c["returns"], "failed": c["failed"], "redelivered": c["redelivered"],
                      "failed_created_date": c["failed_created_date"]})
        day += timedelta(days=1)
    by_channel = []
    for ch in sorted({r["order_channel"] or "khac" for r in rows}):
        c = counts_of([r for r in rows if (r["order_channel"] or "khac") == ch])
        by_channel.append({"channel": ch, "returns": c["returns"], "failed": c["failed"], "redelivered": c["redelivered"],
                           "affected_orders": c["affected_orders"]})
    by_source = [{"source": s, "label": SOURCE_LABEL[s], **unit3([r for r in rows if _in_source(r, s)])}
                 for s in SOURCE_FILTERS if s != "all"]
    unfiltered = not sku and not carrier and source == "all"
    den = find_denominator(db, ws, a, b, channel)
    total = den.total_orders if den else None
    ratios = {"return_order_rate": None, "failed_order_rate": None}
    reason = ""
    if not unfiltered:
        reason = "filtered"
    elif den is None:
        reason = "missing"
    else:
        ratios["return_order_rate"] = rules.ratio(counts["returns"]["orders"], total, counts["affected_orders"])
        ratios["failed_order_rate"] = rules.ratio(counts["failed"]["orders"], total, counts["affected_orders"])
        if ratios["return_order_rate"] is None and ratios["failed_order_rate"] is None and counts["affected_orders"]:
            reason = "invalid"
    message = {"": "", "filtered": "Báo cáo đang lọc theo SKU / ĐVVC / nguồn: không có mẫu số đúng bộ lọc nên không tính tỷ lệ.",
               "missing": f"Chưa có mẫu số (tổng đơn bán) cho kỳ {a} → {b}, kênh {channel}. Nhập mẫu số để xem tỷ lệ hoàn.",
               "invalid": "Mẫu số nhỏ hơn số đơn hoàn/hủy đã có trong kỳ hoặc bằng 0: không tính tỷ lệ. Kiểm tra lại mẫu số."}[reason]
    return {
        "from": a, "to": b, "channel": channel, "source": source, "sku": sku, "carrier": carrier, "unfiltered": unfiltered,
        "date_rules": DATE_RULES, "counts": counts, "daily": daily, "by_channel": by_channel, "by_source": by_source,
        "date_fallback": {"cases": len([r for r in rows if r["fallback"]]), "orders": counts["failed_created_date"]["orders"]},
        "coverage": {"events": len(rows), "undated": undated_count(db, ws, channel), "personal_masked": not can_see_personal(ctx)},
        "denominator": {"exists": den is not None, "id": str(den.id) if den else None, "total_orders": total,
                        "revision": den.revision if den else 0, "note": den.note if den else "", "scope_key": den.scope_key if den else
                        rules.denominator_key(a, b, "", channel), "reason": reason, "message": message},
        "ratios": {**ratios, "denominator_missing": den is None, "shown": any(v is not None for v in ratios.values())},
        "notes": ["Tỷ lệ = số đơn hoàn (hoặc hủy/bom còn lại) ÷ tổng đơn bán nhập tay của đúng kỳ và kênh; chỉ tính khi báo cáo không lọc theo SKU, "
                  "ĐVVC hay nguồn.", "Phát lại thành công tính theo kết quả đến hiện tại và không cộng vào hủy/bom còn lại."]}


def ratio_for_overview(db: Session, ws: uuid.UUID, a: str, b: str, channel: str = "all") -> dict:
    """What the Returns overview needs from the V25 report: the return orders, the denominator and the V25 ratio."""
    if rules.range_error(a, b, required=True):
        return {"return_orders": None, "denominator": None, "return_rate": None, "denominator_missing": True}
    rows = case_rows(db, ws, a, b, channel=channel)
    counts = counts_of(rows)
    den = find_denominator(db, ws, a, b, channel)
    total = den.total_orders if den else None
    return {"return_orders": counts["returns"]["orders"], "affected_orders": counts["affected_orders"], "denominator": total,
            "return_rate": rules.ratio(counts["returns"]["orders"], total, counts["affected_orders"]) if den else None,
            "denominator_missing": den is None}


# ----------------------------------------------------------------------------- refund summary (shares the rows)

def refund_summary(db: Session, ctx: Ctx, a: str, b: str, channel: str = "all") -> dict:
    err = rules.range_error(a, b, required=True)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    rows = [r for r in case_rows(db, ctx.workspace_id, a, b, channel=channel) if r["is_return"]]
    by_kind = {k: [r for r in rows if r["kind"] == k] for k in (rules.RETURN_WITH_GOODS, rules.REGULAR_REFUND, rules.SAMPLE_REFUND)}
    refund = by_kind[rules.REGULAR_REFUND] + by_kind[rules.SAMPLE_REFUND]
    states = [rules.check_state(r["refund_check_status"] or ("sample" if r["refund_manual_group"] == "sample" else
                                                             (r["refund_reason_code"] if rules.manual_is_valid(r["refund_manual_group"] or "",
                                                                                                                 r["refund_reason_code"] or "",
                                                                                                                 r["refund_manual_reason"] or "") else "")))
              for r in refund]
    return {"from": a, "to": b, "channel": channel,
            "groups": [{"group": g, "kind": k, "label": rules.GROUP_LABEL[k], **unit3(by_kind[k])}
                       for g, k in (("return_refund", rules.RETURN_WITH_GOODS), ("refund_only", rules.REGULAR_REFUND), ("sample", rules.SAMPLE_REFUND))],
            "refund_only_total": unit3(refund), "checked": sum(s["checked"] for s in states), "unchecked": sum(not s["checked"] for s in states),
            "by_check_status": [{"code": code, "label": rules.REFUND_CHECK_LABEL.get(code, "Chưa có trạng thái"),
                                 "cases": sum(s["code"] == code for s in states)} for code in ("", *rules.REFUND_CHECK_LABEL)],
            "manual_classified": sum(rules.manual_is_valid(r["refund_manual_group"] or "", r["refund_reason_code"] or "", r["refund_manual_reason"] or "")
                                     for r in refund)}


# ----------------------------------------------------------------------------- header strip

def overview(db: Session, ctx: Ctx) -> dict:
    from . import returns_v25_delivery as delivery
    ws = ctx.workspace_id
    base = [C.workspace_id == ws, ~C.source_inactive, core.eligible_sql()]
    counts = delivery.hub_counts(db, ctx, base)
    now = svc.now()
    start, end = core.day_bounds(now)
    follow = core.needs_followup_sql()
    due_today = db.scalar(select(func.count()).select_from(C).outerjoin(E, E.case_id == C.id)
                          .where(*base, follow, E.delivery_followup_at >= start, E.delivery_followup_at < end)) or 0
    today = now.astimezone(rules.VN_TZ).date()
    m_from = today.replace(day=1)
    m_to = (m_from + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    a, b = m_from.isoformat(), m_to.isoformat()
    rows = case_rows(db, ws, a, b)
    channels = sorted({r["order_channel"] for r in rows if r["order_channel"]})
    dens = db.scalars(select(ReturnDenominator).where(ReturnDenominator.workspace_id == ws, ReturnDenominator.start_date <= b,
                                                      ReturnDenominator.end_date >= a, ReturnDenominator.customer_key == ""))
    have = {rules.channel_of_key(d.scope_key) for d in dens}
    all_ok = "all" in have
    missing = [] if all_ok else [ch for ch in channels if ch not in have]
    refund_rows = [r for r in rows if r["is_return"] and r["kind"] != rules.RETURN_WITH_GOODS]
    unchecked_all = db.execute(select(C.id, C.workflow, C.refund_only, C.return_type, C.reason_text, E.v25_return_sub_type, E.refund_manual_group,
                                      E.refund_reason_code, E.refund_manual_reason, E.refund_check_status)
                               .select_from(C).outerjoin(E, E.case_id == C.id)
                               .where(C.workspace_id == ws, ~C.source_inactive, C.workflow == "customer_return",
                                      or_(C.refund_only, E.v25_return_sub_type != ""))).mappings().all()
    unclassified = 0
    for r in unchecked_all:
        if not (r["refund_only"] or rules.is_refund_only_type(r["v25_return_sub_type"]) or rules.is_refund_only_type(r["return_type"])):
            continue
        valid = rules.manual_is_valid(r["refund_manual_group"] or "", r["refund_reason_code"] or "", r["refund_manual_reason"] or "")
        code = r["refund_check_status"] or ("sample" if r["refund_manual_group"] == "sample" else r["refund_reason_code"] if valid else "")
        unclassified += not rules.check_state(code)["checked"]
    return {"waiting_receipt": counts["awaiting_receipt"], "delivery_issues": counts["metrics"]["followup"],
            "mismatch": counts["metrics"]["mismatch"], "followups_due_today": due_today, "followups_overdue": counts["metrics"]["overdue"],
            "unassigned": counts["metrics"]["unassigned"], "refund_only_unclassified": unclassified,
            "refund_only_this_month": len(refund_rows),
            "denominators_missing": {"month": a[:7], "from": a, "to": b, "count": len(missing), "channels": missing,
                                     "has_all_channels": all_ok, "cases_this_month": len(rows)}}
