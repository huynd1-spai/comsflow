"""Shared loaders of the marketing module: the KOC directory, booking terms and sample rows as plain dicts for the pure engines."""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..engines.marketing_koc import extract_username


def lock(db: Session, ws: uuid.UUID, what: str) -> None:
    """Serialise concurrent writers of one kind inside a workspace until the transaction ends."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"mkt:{what}:{ws}"})


@dataclass
class Koc:
    partner: m.Partner
    profile: mk.KocProfile | None
    accounts: list[mk.KocAccount] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.partner.id)

    @property
    def primary(self) -> mk.KocAccount | None:
        pid = self.profile.primary_account_id if self.profile else None
        return next((a for a in self.accounts if a.id == pid), None) or next((a for a in self.accounts if a.status == "active"), None) \
            or (self.accounts[0] if self.accounts else None)

    @property
    def master_handle(self) -> str:
        """Handle typed in Master Data for a KOC that has no account record yet."""
        return "" if self.accounts else extract_username((self.partner.extra or {}).get("tiktok_handle"))

    @property
    def username(self) -> str:
        a = self.primary
        return a.handle if a else self.master_handle

    @property
    def aliases(self) -> set[str]:
        return {a.handle for a in self.accounts} | ({self.master_handle} if self.master_handle else set())

    @property
    def source_type(self) -> str:
        return self.profile.source_type if self.profile else "ORGANIC"

    @property
    def agency_id(self) -> str | None:
        return str(self.profile.agency_partner_id) if self.profile and self.profile.agency_partner_id else None

    @property
    def owner(self) -> str:
        return self.profile.owner_name if self.profile else ""

    @property
    def city(self) -> str:
        return self.profile.city if self.profile else ""


def koc_directory(db: Session, ws: uuid.UUID, ids: list[uuid.UUID] | None = None) -> dict[str, Koc]:
    stmt = select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "koc")
    if ids is not None:
        stmt = stmt.where(m.Partner.id.in_(ids))
    out = {str(p.id): Koc(p, None) for p in db.scalars(stmt.order_by(m.Partner.code))}
    for pr in db.scalars(select(mk.KocProfile).where(mk.KocProfile.workspace_id == ws)):
        if k := out.get(str(pr.partner_id)):
            k.profile = pr
    for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws).order_by(mk.KocAccount.handle)):
        if k := out.get(str(a.partner_id)):
            k.accounts.append(a)
    return out


def get_directory_entry(db: Session, ws: uuid.UUID, partner_id: uuid.UUID) -> Koc:
    return koc_directory(db, ws, [partner_id])[str(partner_id)]


def username_index(directory: dict[str, Koc]) -> dict[str, set[str]]:
    """username (primary, alias or Master Data handle) -> KOC ids. Used both for de-duplication and affiliate matching."""
    out: dict[str, set[str]] = defaultdict(set)
    for kid, k in directory.items():
        for u in k.aliases:
            out[u].add(kid)
    return out


def agency_names(db: Session, ws: uuid.UUID) -> dict[str, str]:
    return {str(i): n for i, n in db.execute(select(m.Partner.id, m.Partner.name).where(m.Partner.workspace_id == ws, m.Partner.type == "agency"))}


def booking_infos(db: Session, ws: uuid.UUID) -> dict[str, dict]:
    """Every booking with its reference terms. Bookings created before the terms table get derived defaults (open-ended period)."""
    terms = {t.booking_id: t for t in db.scalars(select(mk.BookingTerms).where(mk.BookingTerms.workspace_id == ws))}
    out: dict[str, dict] = {}
    for b in db.scalars(select(mk.Booking).where(mk.Booking.workspace_id == ws)):
        t = terms.get(b.id)
        out[str(b.id)] = {
            "id": str(b.id), "koc_id": str(b.koc_partner_id), "agency_id": str(b.agency_partner_id) if b.agency_partner_id else None,
            "status": b.status, "fee": int(b.fixed_fee or 0), "agency_fee": int(t.agency_fee if t else 0),
            "booking_type": t.booking_type if t else ("AGENCY" if b.agency_partner_id else "SHOP"),
            "owner": t.owner_name if t else "", "start": t.start_date if t else None, "end": t.end_date if t else None,
            "attribution_approved": bool(t and t.attribution_approved), "booked_at": b.booked_at,
        }
    return out


def sample_rows(db: Session, ws: uuid.UUID, directory: dict[str, Koc] | None = None, *, koc_id: uuid.UUID | None = None,
                booking_id: uuid.UUID | None = None) -> list[dict]:
    """Non-archived samples, newest first. Source / agency fall back to the KOC profile and the owner comes from the profile."""
    directory = directory if directory is not None else koc_directory(db, ws)
    agencies = agency_names(db, ws)
    S = mk.Sample
    stmt = select(S).where(S.workspace_id == ws, S.archived_at.is_(None))
    if koc_id:
        stmt = stmt.where(S.koc_partner_id == koc_id)
    if booking_id:
        stmt = stmt.where(S.booking_id == booking_id)
    out = []
    for s in db.scalars(stmt.order_by(S.created_date.desc(), S.created_at.desc(), S.code.desc())):
        k = directory.get(str(s.koc_partner_id))
        source = s.source_type or (k.source_type if k else "ORGANIC")
        agency = str(s.agency_partner_id) if s.agency_partner_id else (k.agency_id if k and source == "AGENCY" else None)
        out.append({
            "id": str(s.id), "code": s.code, "koc_id": str(s.koc_partner_id), "koc_partner_id": str(s.koc_partner_id), "koc_name": k.partner.name if k else None,
            "username": k.username if k else "", "city": k.city if k else "", "owner": k.owner if k else "",
            "booking_id": str(s.booking_id) if s.booking_id else None, "order_id": str(s.order_id) if s.order_id else None, "origin": s.origin,
            "source_type": source, "agency_partner_id": agency, "agency_name": agencies.get(agency or "", ""), "status": s.status,
            "warehouse_id": s.warehouse_id, "carrier": s.carrier, "tracking": s.tracking,
            "created_date": s.created_date.isoformat() if s.created_date else None,
            "ship_date": s.ship_date.isoformat() if s.ship_date else None,
            "delivered_date": s.delivered_date.isoformat() if s.delivered_date else None,
            "ship_cost": int(s.ship_cost), "packing_cost": int(s.packing_cost), "other_cost": int(s.other_cost),
            "phone": s.phone, "address": s.address, "notes": s.notes, "version": s.version,
            "items": [{"sku_code": i.sku_code, "product_code": i.product_code, "color": i.color, "size": i.size, "qty": i.qty,
                       "unit_cost": i.unit_cost, "cost_origin": i.cost_origin} for i in s.items],
        })
    return out
