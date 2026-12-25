"""Read shipping-label PDFs into the list of parcels to ship (ported from the reference app).

Supported label families: Shopee / SPX Express, Shopee / GHN, TikTok Shop / J&T Express, TikTok Shop / BEST Express.
Parcels are counted by unique tracking code, never by page count; the file name is never used to recognise anything; a
product continuation page is attached only to the label immediately before it with the same order id. Any doubtful page is an
error and a file with errors is not saved. Image-only or password protected PDFs are not supported.

``analyze_pages`` is pure (text in, parcels out). ``extract_pages`` gets the text with PDFium (pypdfium2)."""
from __future__ import annotations

import ctypes
import hashlib
import re
import threading
import unicodedata
from typing import Any

from .common import strip_accents

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 3000
MAX_PDF_TEXT = 12_000_000

SHOPEE, TIKTOK = "shopee", "tiktok"
CHANNEL_NAME = {SHOPEE: "Shopee", TIKTOK: "TikTok Shop"}
SUPPORTED = {SHOPEE: ("SPX Express", "GHN"), TIKTOK: ("J&T Express", "BEST Express")}

_SHOPEE_ERROR = ("Chưa nhận dạng chắc chắn tem Shopee/SPX hoặc GHN: cần một Mã vận đơn SPXVN hoặc GHN (G + 7 chữ/số), Mã đơn hàng và "
                 "OrderSN trùng nhau. Trang sản phẩm tiếp theo phải có OrderSN khớp tem liền trước. Kiểm tra file gốc; không lấy số trang làm số đơn.")
_TIKTOK_ERROR = ("Chưa nhận dạng chắc chắn tem: cần một mã J&T (86 + 10 số) hoặc BEST (TTVN và dấu hãng BEST hoặc đầy đủ biểu mẫu giao hàng TikTok) "
                 "in lặp, cùng một Order ID. Trang sản phẩm tiếp theo cần Order ID khớp tem liền trước; trang ảnh/mẫu khác cần file gốc hoặc CSV/XLSX.")


class PdfError(ValueError):
    pass


def _unique(values) -> list[str]:
    return list(dict.fromkeys(values))


def format_pages(pages: list[int], max_ranges: int = 12) -> str:
    ordered = sorted(set(pages))
    ranges, i = [], 0
    while i < len(ordered):
        start = ordered[i]
        while i + 1 < len(ordered) and ordered[i + 1] == ordered[i] + 1:
            i += 1
        ranges.append(str(start) if start == ordered[i] else f"{start}–{ordered[i]}")
        i += 1
    return ", ".join(ranges[:max_ranges]) + (", …" if len(ranges) > max_ranges else "")


def analyze_pages(pages: list[str], file_hash: str = "") -> dict:
    labels: dict[str, dict] = {}
    errors: list[dict] = []
    duplicate_pages = continuation_pages = 0
    block: dict[str, Any] | None = None  # the label being assembled with its adjacent product pages

    def fail(page: int, message: str) -> None:
        errors.append({"page": page, "message": message})

    def finish_block() -> None:
        nonlocal block, duplicate_pages, continuation_pages
        if block is None:
            return
        label = block["label"]
        if block.get("order_confirmed") is False:
            fail(label["pages"][0], "Tem Shopee có Mã đơn hàng nhưng chưa có OrderSN khớp trên tem hoặc trang sản phẩm liền sau.")
        elif not block["has_products"]:
            fail(label["pages"][0], "Tem có mã vận đơn và Order ID nhưng thiếu bảng sản phẩm trên tem hoặc các trang tiếp liền cùng Order ID.")
        else:
            previous = labels.get(label["tracking_code"])
            if previous and any(previous[k] != label[k] for k in ("order_id", "carrier", "channel")):
                fail(label["pages"][0], f"Mã {label['tracking_code']} xuất hiện với nhiều Order ID hoặc hãng khác nhau.")
            else:
                if previous:
                    previous["pages"] += label["pages"]
                    duplicate_pages += 1
                else:
                    labels[label["tracking_code"]] = label
                continuation_pages += len(label["pages"]) - 1
        block = None

    for page, raw in enumerate(pages, start=1):
        normalized = unicodedata.normalize("NFKC", raw or "").replace(" ", " ")
        plain = strip_accents(normalized)
        compact = re.sub(r"\s+", "", plain)
        spx = re.findall(r"(?<![A-Z0-9])SPXVN\d{11}[A-Z](?![A-Z0-9])", normalized, re.I)
        labelled = [x.upper() for x in re.findall(r"Ma\s*van\s*don\s*:\s*(\S+)", plain, re.I)]
        shopee_ids = _unique(x.upper() for x in re.findall(r"Ma\s*don\s*hang\s*:\s*([A-Z0-9]{14})(?![A-Z0-9])", plain, re.I))
        order_sns = _unique(x.upper() for x in re.findall(r"OrderSN\s*:\s*([A-Z0-9]{14})(?![A-Z0-9])", normalized, re.I))
        shopee_products = bool(re.search(r"Noidunghang\(TongSLsanpham:", compact, re.I)
                               or (re.search(r"THONGTINDONHANG", compact, re.I) and re.search(r"Tensanpham", compact, re.I)))

        # ------------------------------------------------ Shopee
        if spx or shopee_ids or order_sns or any(re.fullmatch(r"G[A-Z0-9]{7}", c) for c in labelled):
            spx_codes = _unique(x.upper() for x in spx)
            tracking = labelled[0] if labelled else ""
            # GHN is only read from the "Mã vận đơn" label: product / SKU text can contain eight-letter G words
            carrier = ("SPX Express" if re.fullmatch(r"SPXVN\d{11}[A-Z]", tracking) else
                       "GHN" if re.fullmatch(r"G[A-Z0-9]{7}", tracking) else None)
            if (not spx_codes and not re.search(r"Mavandon:", compact, re.I) and block and block["label"]["channel"] == SHOPEE
                    and len(order_sns) == 1 and (not shopee_ids or shopee_ids == order_sns)
                    and block["label"]["order_id"] == order_sns[0] and shopee_products):
                block["label"]["pages"].append(page)
                block["has_products"] = block["order_confirmed"] = True
                continue
            finish_block()
            if (carrier is None or len(labelled) != 1
                    or (spx_codes != [tracking] if carrier == "SPX Express" else bool(spx_codes))
                    or len(shopee_ids) != 1 or len(order_sns) > 1 or (order_sns and shopee_ids[0] != order_sns[0])
                    or re.search(r"(?<![A-Z0-9])(?:86\d{10}|TTVN\d{8,16})(?![A-Z0-9])", normalized, re.I)):
                fail(page, _SHOPEE_ERROR)
                continue
            block = {"label": {"tracking_code": tracking, "order_id": shopee_ids[0], "carrier": carrier, "channel": SHOPEE, "pages": [page]},
                     "has_products": shopee_products, "order_confirmed": len(order_sns) == 1}
            continue

        # ------------------------------------------------ TikTok
        jt = re.findall(r"(?<![A-Z0-9])86\d{10}(?![A-Z0-9])", normalized, re.I)
        best = re.findall(r"(?<![A-Z0-9])TTVN\d{8,16}(?![A-Z0-9])", normalized, re.I)
        matches = [x.upper() for x in jt + best]
        candidates = _unique(matches)
        best_marker = bool(re.search(r"TT[\s-]*VN[\s-]*BEST|\bBEST[\s-]+EXPRESS\b", normalized, re.I))
        carrier = "BEST Express" if best else "J&T Express"
        order_ids = _unique(re.findall(r"Order\s*ID\s*:\s*(\d{15,25})(?!\d)", normalized, re.I))
        has_products = bool(re.search(r"Product\s+Name", normalized, re.I))
        # some real TikTok/BEST labels draw the carrier logo as an image: then require the whole shipping form
        shipping_form = (all(re.search(p, plain, re.I) for p in (
            r"Nguoi\s*gui\s*:?", r"Nguoi\s*nhan\s*:?", r"Trong\s*luong\s*:", r"Thoi\s*gian\s*dat\s*hang\s*:", r"Ngay\s*giao\s*du\s*kien\s*:"))
            and len(re.findall(r"Order\s*ID\s*:\s*\d{15,25}(?!\d)", normalized, re.I)) >= 2)
        continuation = has_products or bool(re.search(r"Qty\s+Total\s*:", normalized, re.I))
        # a continuation page has no shipping block: never swallow another carrier's label because the order id repeats
        shipping_block = best_marker or bool(re.search(r"J\s*&\s*T|Người\s+(?:gửi|nhận)|\bCOD\b|\b(?:SPXVN|TTVN)[A-Z0-9]+", normalized, re.I))
        if not candidates and not shipping_block and continuation and len(order_ids) == 1:
            if block and block["label"]["channel"] == TIKTOK and block["label"]["order_id"] == order_ids[0]:
                block["label"]["pages"].append(page)
                block["has_products"] = block["has_products"] or has_products
                continue
            finish_block()
            fail(page, "Trang sản phẩm tiếp theo không khớp Order ID của tem ngay trước đó hoặc thiếu tem đứng trước. Không tự ghép để tránh đếm nhầm kiện.")
            continue
        finish_block()
        if ((carrier == "BEST Express" and not (best_marker or shipping_form)) or (carrier == "J&T Express" and best_marker)
                or len(candidates) != 1 or len(matches) < 2 or len(order_ids) != 1):
            fail(page, _TIKTOK_ERROR)
            continue
        block = {"label": {"tracking_code": candidates[0], "order_id": order_ids[0], "carrier": carrier, "channel": TIKTOK, "pages": [page]},
                 "has_products": has_products}

    finish_block()
    result = list(labels.values())
    carriers = _unique(x["carrier"] for x in result)
    channels = _unique(x["channel"] for x in result)
    if len(carriers) > 1 or len(channels) > 1:
        groups = []
        for carrier in carriers:
            for channel in channels:
                group = [x for x in result if x["carrier"] == carrier and x["channel"] == channel]
                if group:
                    groups.append(f"{CHANNEL_NAME[channel]} / {carrier}: {len(group)} vận đơn, trang "
                                  f"{format_pages([p for x in group for p in x['pages']], 6)}")
        fail(0, f"PDF có nhiều hãng/sàn: {'; '.join(groups)}. Tách mỗi file theo một sàn/hãng.")
    return {"hash": file_hash, "page_count": len(pages), "labels": result, "duplicate_pages": duplicate_pages,
            "continuation_pages": continuation_pages, "order_count": len({(x["channel"], x["order_id"]) for x in result}),
            "errors": errors, "carriers": carriers, "channels": channels}


# ----------------------------------------------------------------------------- text extraction

_PDFIUM_LOCK = threading.Lock()  # PDFium is not thread-safe


def _lines_by_position(textpage) -> str:
    """Shopee labels draw text in an order that is not the reading order: rebuild lines from glyph positions
    (same baseline -> sorted by x; a space only across a physical gap)."""
    from pypdfium2 import raw

    glyphs = []
    x, y = ctypes.c_double(), ctypes.c_double()
    for i in range(textpage.count_chars()):
        ch = textpage.get_text_range(i, 1)
        if not ch or ch in "\r\n" or not raw.FPDFText_GetCharOrigin(textpage.raw, i, ctypes.byref(x), ctypes.byref(y)):
            continue
        left, _, right, _ = textpage.get_charbox(i, loose=True)
        glyphs.append((y.value, x.value, left, right, ch))
    lines: list[tuple[float, list]] = []
    for g in sorted(glyphs, key=lambda g: -g[0]):
        if not lines or abs(lines[-1][0] - g[0]) > 1:
            lines.append((g[0], []))
        lines[-1][1].append(g)
    out = []
    for _, items in lines:
        items.sort(key=lambda g: g[1])
        text, edge = "", None
        for _, _, left, right, ch in items:
            if edge is not None and left - edge > 1:
                text += " "
            text += ch
            edge = right
        out.append(text)
    return "\n".join(out)


def extract_pages(data: bytes) -> list[str]:
    if not data or len(data) > MAX_PDF_BYTES or data[:5] != b"%PDF-":
        raise PdfError(f"Chọn PDF hợp lệ, tối đa {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    import pypdfium2 as pdfium

    with _PDFIUM_LOCK:
        try:
            doc = pdfium.PdfDocument(data)
        except Exception as e:
            raise PdfError("Không đọc được PDF. Hãy chọn bản tải gốc không khóa mật khẩu; PDF ảnh chưa được hỗ trợ.") from e
        try:
            count = len(doc)
            if not 1 <= count <= MAX_PDF_PAGES:
                raise PdfError(f"PDF phải có từ 1 đến {MAX_PDF_PAGES:,} trang; hãy tách file lớn hơn.")
            pages, total = [], 0
            for i in range(count):
                page = doc[i]
                textpage = page.get_textpage()
                text = textpage.get_text_range().replace("\r\n", "\n").replace("￾", "")
                if re.search(r"SPXVN|OrderSN", text, re.I):
                    text = _lines_by_position(textpage)
                total += len(text)
                if total > MAX_PDF_TEXT:
                    raise PdfError("Nội dung PDF quá lớn; hãy tách file.")
                pages.append(text)
                textpage.close()
                page.close()
            return pages
        finally:
            doc.close()


def parse_pdf(data: bytes) -> dict:
    return analyze_pages(extract_pages(data), hashlib.sha256(data).hexdigest())
