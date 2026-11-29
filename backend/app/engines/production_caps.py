"""Capabilities of the production module (slide 37): what a person may do, independent of the workspace role.

A person can hold several capabilities. Without an explicit grant, the defaults below are derived from the workspace role.
Sample-making and QC recording are new kinds of work, so no non-administrator role gets QC recording by default.
"""
from __future__ import annotations

CAPABILITIES: dict[str, str] = {
    "plan": "Kế hoạch: SKU, dữ liệu bán, tồn, công thức gối",
    "sample_edit": "Làm mẫu: soạn / sửa mẫu nháp, gửi nghiệm thu",
    "sample_approve": "Duyệt chốt / trả lại phiên bản mẫu",
    "order_edit": "Tạo / sửa lệnh nháp, hủy phần còn chờ",
    "order_approve": "Duyệt lệnh: xác nhận SX, sửa cam kết, đổi chuẩn, đổi lịch giao, chốt lệnh, xóa / khôi phục",
    "receive": "Kho: nhận và cộng dồn hàng thực tế",
    "receive_exception": "Duyệt ngoại lệ nhận hàng: ghi lùi ngày",
    "qc_record": "QC: ghi kết quả kiểm",
    "qc_approve": "Duyệt QC, override số đo, duyệt chuẩn ngoại lệ",
    "defect_handle": "Thực hiện gửi sửa / nhận lại / hoàn trả hàng lỗi",
    "defect_approve": "Duyệt phương án, loại bỏ, chấp nhận thiếu, giao bù, đóng case",
    "settings": "Thiết lập: tiêu chí QC, xưởng",
    "admin": "Quản trị: đảo phiếu nhận, nhập toàn bộ file tồn, mở phiếu của người khác",
}
ADMIN_ONLY_CAPABILITY = "admin"  # tied to the Owner / Admin workspace roles, never granted to other roles
ALL = tuple(CAPABILITIES)

ROLE_DEFAULTS: dict[str, tuple[str, ...]] = {
    "owner": ALL,
    "admin": ALL,
    # the previous "manager" was planner + manager: planning and every approval gate, but not recording QC results
    "manager": ("plan", "sample_edit", "sample_approve", "order_edit", "order_approve", "receive", "receive_exception",
                "qc_approve", "defect_handle", "defect_approve", "settings"),
    "warehouse": ("receive", "defect_handle"),
    "accountant": (),
}

# keys the earlier screens use
LEGACY_KEYS = {"plan": "plan", "order": "order_edit", "archive": "order_approve", "receive": "receive", "admin": "admin"}


def defaults_for(role: str) -> tuple[str, ...]:
    return ROLE_DEFAULTS.get(role, ())


def effective(role: str, granted: list[str] | None) -> set[str]:
    """The owner always keeps everything (nobody can lock the workspace out)."""
    if role == "owner":
        return set(ALL)
    have = set(defaults_for(role) if granted is None else granted) & set(ALL)
    if role == "admin":
        have.add(ADMIN_ONLY_CAPABILITY)
    else:
        have.discard(ADMIN_ONLY_CAPABILITY)
    return have


def legacy_permissions(caps: set[str]) -> dict[str, bool]:
    return {old: new in caps for old, new in LEGACY_KEYS.items()}
