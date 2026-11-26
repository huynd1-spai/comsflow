"""Small synthetic, text-only label PDFs for tests (ASCII, built-in Helvetica). No customer data."""
from __future__ import annotations


def label_text(code: str = "862000000001", order: str = "586000000000000001") -> str:
    """TikTok shipping label: the tracking code is printed twice, then the product table."""
    return f"{code}\n{code}\nOrder ID: {order}\nProduct Name SKU Seller SKU Qty\nTest item\nQty Total: 1\nOrder ID: {order}"


def continuation_text(order: str = "586000000000000001") -> str:
    return f"In transit by: 19/10/2026 23:59\nProduct Name SKU Seller SKU Qty\nQty Total: 2\nTikTok Shop\nOrder ID: {order}"


def best_label_text(code: str = "TTVN0000000001", order: str = "586000000000000001") -> str:
    return "TikTok Shop\nBEST EXPRESS\nTT-VN-BEST-COD-STD\n" + label_text(code, order)


def shopee_label_text(code: str = "SPXVN00000000001A", order: str = "261020TEST0001") -> str:
    return (f"Ma van don: {code}\nMa don hang: {order}\nNoi dung hang (Tong SL san pham: 1)\nTHONG TIN DON HANG\n"
            f"OrderSN: {order} package 1\nSKU Ten san pham SL\nTEST ITEM 1")


def shopee_continuation_text(order: str = "261020TEST0001") -> str:
    return f"THONG TIN DON HANG\nOrderSN: {order} package 1\nSKU Ten san pham SL\nTEST ITEM 2"


def make_pdf(pages: list[str]) -> bytes:
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{' '.join(f'{4 + i * 2} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 298 420] /Resources << /Font << /F1 3 0 R >> >> "
                       f"/Contents {5 + i * 2} 0 R >>")
        escaped = [s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for s in text.split("\n")]
        stream = "BT /F1 9 Tf 12 400 Td 13 TL " + "\n".join(f"({s}) Tj T*" for s in escaped) + " ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    pdf = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects):
        offsets.append(len(pdf))
        pdf += f"{i + 1} 0 obj\n{obj}\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{n:010d} 00000 n \n" for n in offsets)
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return pdf.encode("ascii")
