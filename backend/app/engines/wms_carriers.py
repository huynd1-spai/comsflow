"""Carrier recognition shared by outbound scanning, source imports and returns (pure functions).

Priority: carrier already verified on a record > carrier name written in the source file > configured tracking prefix
(longest wins) > full tracking-code format. A prefix / format is only ever a hint for unknown codes: it never confirms
that a parcel exists. A format never invents a carrier that is missing from Master Data.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from .common import strip_accents

# (canonical name, name keys, full-code pattern, description)
FORMATS: tuple[tuple[str, tuple[str, ...], re.Pattern, str], ...] = (
    ("J&T Express", ("jtexpress", "jt", "jnt"), re.compile(r"^8[56]\d{10}$"), "85/86 · 12 chữ số"),
    ("SPX Express", ("spxexpress", "spx", "shopeeexpress"), re.compile(r"^SPXVN\d{11}[A-Z]$"), "SPXVN · 11 số và 1 chữ"),
    ("BEST Express", ("bestexpress", "best"), re.compile(r"^TTVN\d{8,16}$"), "TTVN · 8–16 chữ số"),
    ("GHN", ("ghn", "giaohangnhanh"), re.compile(r"^(?:VNGH\d{11}|G[A-Z0-9]{7})$"), "VNGH · 11 số, hoặc G · 7 chữ/số"),
    ("Viettel Post", ("viettelpost", "vtp"), re.compile(r"^VTPVN\d{10}$"), "VTPVN · 10 chữ số"),
)
# Extra name keys that are not tied to a code format.
OTHER_FAMILIES: tuple[tuple[str, ...], ...] = (("ghtk", "giaohangtietkiem"), ("ninjavan",))


def carrier_key(name: Any) -> str:
    """Accent-, case- and punctuation-insensitive form of a carrier name ('J&T Express' -> 'jtexpress')."""
    return re.sub(r"[^a-z0-9]", "", strip_accents(name or "").lower())


def family_keys(keys: Iterable[str]) -> set[str]:
    """Add every well-known synonym of the given name keys."""
    out = {k for k in keys if k}
    for fam in [f[1] for f in FORMATS] + list(OTHER_FAMILIES):
        if out & set(fam):
            out |= set(fam)
    return out


def keys_of(carrier: dict) -> set[str]:
    raw = [carrier_key(carrier.get("name")), carrier_key(carrier.get("code"))]
    raw += [carrier_key(a) for a in carrier.get("aliases") or []]
    return family_keys(raw)


def match_name(name: str, carriers: list[dict]) -> dict | None:
    """Master Data carrier meant by a name written in a file: exact name/code/alias first, then a unique synonym."""
    key = carrier_key(name)
    if not key:
        return None
    exact = [c for c in carriers if key in (carrier_key(c.get("name")), carrier_key(c.get("code")))
             or key in {carrier_key(a) for a in c.get("aliases") or []}]
    if exact:
        return exact[0]
    wanted = family_keys([key])
    loose = [c for c in carriers if keys_of(c) & wanted]
    return loose[0] if len(loose) == 1 else None


def code_format(code: str) -> tuple[str, tuple[str, ...], str] | None:
    for name, keys, pattern, desc in FORMATS:
        if pattern.match(code):
            return name, keys, desc
    return None


def _by_prefix(code: str, carriers: list[dict]) -> dict | None:
    best_len, best = 0, []
    for c in carriers:
        for p in c.get("prefixes") or []:
            if p and code.startswith(p):
                if len(p) > best_len:
                    best_len, best = len(p), [c]
                elif len(p) == best_len and all(b["id"] != c["id"] for b in best):
                    best.append(c)
    return best[0] if len(best) == 1 else None


def identify(code: str, carriers: list[dict], source_name: str = "", known_id: Any = None, known_name: str = "") -> dict:
    """carriers: [{id, name, code, prefixes, aliases}].

    Returns {carrier_id, carrier_name, origin (verified|file|prefix|format|unknown), conflict, hint, missing_catalog}.
    """
    known = next((c for c in carriers if known_id and str(c["id"]) == str(known_id)), None)
    from_file = match_name(source_name, carriers)
    from_prefix = _by_prefix(code, carriers)
    fmt = code_format(code) if from_prefix is None else None
    from_format = None
    if fmt:
        candidates = [c for c in carriers if keys_of(c) & set(fmt[1])]
        exact = [c for c in candidates if carrier_key(c["name"]) == carrier_key(fmt[0])]
        from_format = exact[0] if exact else (candidates[0] if len(candidates) == 1 else None)
    hinted = from_prefix or from_format
    chosen, origin = None, "unknown"
    for cand, label in ((known, "verified"), (from_file, "file"), (from_prefix, "prefix"), (from_format, "format")):
        if cand is not None:
            chosen, origin = cand, label
            break
    cid, cname = (chosen["id"], chosen["name"]) if chosen else (None, "")
    if known is None and known_name:
        cid, cname, origin = None, known_name, "verified"
    elif known is None and source_name.strip() and from_file is None:
        # an unknown name written in the file is kept verbatim: never silently replaced by a guess
        cid, cname, origin = None, source_name.strip()[:150], "file"
    differs = lambda a, b: a is not None and b is not None and a["id"] != b["id"]  # noqa: E731
    conflict = differs(from_file, hinted) or differs(known, from_file) or differs(known, hinted)
    hint = None
    if hinted is not None:
        hint = {"carrier_name": hinted["name"], "source": "prefix" if hinted is from_prefix else "format"}
    return {"carrier_id": cid, "carrier_name": cname, "origin": origin, "conflict": bool(conflict), "hint": hint,
            "missing_catalog": fmt[0] if fmt and from_format is None else None}
