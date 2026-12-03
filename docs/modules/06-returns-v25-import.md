# Nhập dữ liệu app hàng hoàn V25 (Lark Base) vào phân hệ Hàng hoàn

Mã nguồn: `backend/app/services/returns_v25_import.py` (đọc `.base`, xem trước, ghi), `backend/app/models_returns_v25.py` (bảng mới),
`backend/app/services/returns_v25_access.py` (quyền xem dữ liệu cá nhân), `backend/app/routers/returns_v25.py` (API),
`backend/scripts/import_v25_base.py` (dòng lệnh), `backend/tests/test_returns_v25_import.py`.
Chỉ tạo **bảng mới** (`ret2_case_extras`, `ret2_delivery_contacts`, `ret2_denominators`, `ret2_aftersales_*`, `ret2_v25_*`); không sửa bảng cũ.

## Cách dùng
- Dòng lệnh (mặc định chạy thử, không ghi): `cd backend && .venv/bin/python scripts/import_v25_base.py --file "<file>.base" --workspace "<tên hoặc id>" [--warehouse <id|mã|tên>] [--shop <tên>] [--apply]`.
- API (chỉ owner / admin / manager, file ≤ 25 MiB): `POST /api/returns/v25-import/preview` rồi `POST /api/returns/v25-import/apply`
  (multipart: `file`, tùy chọn `warehouse_id`, `shop`; `apply` nhận thêm `expected_sha256` để chắc là đúng file đã xem trước). Trả về báo cáo đối soát (chỉ số lượng và mã, không có dữ liệu cá nhân).
- Chạy lại cùng file không tạo thêm gì. Xem trước chạy đúng quy trình thật trong một savepoint rồi hủy, nên số liệu giống hệt lúc ghi.

## Một dòng V25 thành gì
V25 lưu theo **dòng SKU**. Một hồ sơ ERP = một mã yêu cầu hoàn (`Return_Order_ID`); đơn **Bom hàng / Giao thất bại** dùng mã `DF:<mã đơn>`. Hồ sơ, dòng hàng, kiện, nghĩa vụ nhận hàng, trạng thái chính, lý do, tiền được tạo bằng chính luồng của ERP (`apply_case_source` + `refresh_sharing`), nên trạng thái ERP tính theo quy tắc ERP, không theo nhãn V25. Số lượng ERP là **số áo thực** (`Expected_Units`, combo "2 ÁO" = 2); số lượng của sàn giữ trong `ret2_case_extras.v25_lines`. Shop V25 không có: tham số `shop` (mặc định để trống). Kho: tham số, mặc định kho đang hoạt động đầu tiên.

| V25 | ERP |
|---|---|
| Chờ hàng hoàn về / Chờ nhận kiện | chưa có bản ghi nhận; trạng thái chính do ERP suy ra (cần kiểm tra, đang trung chuyển, không cần hoàn kho…) |
| Hoàn tiền không trả hàng (Refund Only) | không có bản ghi nhận; ERP suy ra "Không cần hoàn kho" từ loại "Refund only" |
| Đã nhận kiện - Chưa kiểm | bản ghi nhận (sổ nhận thực tế, nguồn `scan`) + kiện đã nhận; chưa kiểm |
| Đã nhận hoàn - Hàng nguyên vẹn (intact, "Vẹn nguyên 100%") | đã kiểm, dòng `full` (nhập lại kho được, hướng mặc định) |
| Kiểm xong - Cần tái xử lý (rework, "Có thể tái sử dụng") | đã kiểm, dòng `other` + hướng xử lý `repair`, số lượng tính là hàng tốt |
| Đã nhận hoàn - Lỗi/Hư hỏng (damaged) | dòng `damaged` ("Bị tráo hàng" → `swapped`) |
| Kiểm xong - Thiếu hàng | dòng `short` (thực nhận < cần nhận) |
| Thực nhận nhiều hơn dự kiến (Extra_Units) | dòng `other`, ghi chú "thừa N"; số thừa giữ trong extras |
| Đã nhập lại tồn kho | chỉ là nhãn V25, **không tạo phiếu kho** |

Kiểm hàng: một dòng `ret2_inspections` cho cả hồ sơ (chỉ khi mọi dòng đều đã kiểm), giờ = `Inspected_At`, không có user (tên người kiểm nằm ở extras và sự kiện). Tình trạng cả hồ sơ lấy theo thứ tự nặng trước: tráo, hỏng, thiếu, khác, đủ.
Hồ sơ "phát lại thành công" cho khách mà chưa nhận kho: ERP đặt `no_physical_return`.
Mã vận đơn dùng chung nhiều hồ sơ đều đã nhận: **một** bản ghi nhận "cần xác minh" (quy tắc ERP), các hồ sơ đó chờ quản lý ghép; lịch sử V25 vẫn ở extras.
Người thực hiện ở V25 là tên tự do: lưu thành chữ (extras, sự kiện, `employee_source`), cột user để trống. Tài khoản V25 chỉ vào `ret2_v25_staff`, không tạo user ERP.
Ảnh kiểm hàng là tệp đính kèm Lark, **không có trong file xuất**: chỉ lưu số lượng ảnh (`inspection_photos_count`).

## Dữ liệu cá nhân
Tên khách, tên người mua, số điện thoại, thông tin ngân hàng được nhập đầy đủ vào bảng mới. Chỉ **owner / admin / manager** xem được; vai trò khác nhận giá trị che (`null`, kèm `personal_masked: true`). Mọi API mới phải dùng các hàm trong `returns_v25_access.py` (`can_see_personal`, `extras_dict`, `contact_dict`, `ticket_dict`, `audit_dict`). Báo cáo nhập không in dữ liệu cá nhân.

## Chạy lại / cập nhật
Khóa = (kênh, shop, mã yêu cầu) như danh tính hồ sơ ERP. Cùng `v25_hash` → không đổi; khác → chỉ làm mới extras (việc kho đã làm trong ERP không bị ghi đè); hồ sơ đã có sẵn trong ERP mà chưa có extras → "liên kết" (chỉ thêm extras). Bảng phụ khóa theo mã V25 (contact id, ticket id, event id, member key, batch id, scope key). Hai bảng đơn trùng `Import_Key` hoặc dòng trống được báo cáo, không bỏ im lặng: dòng trùng khác nội dung → giữ dòng đã xử lý nhiều hơn, dòng kia nằm trong `v25_extra.duplicates`.

## Phần làm thêm sau khi nhập (work package 2)
Mã nguồn: `backend/app/engines/returns_v25.py` (luật thuần), `services/returns_v25_{core,delivery,refund,report}.py`, `routers/returns_v25_ops.py` (`/api/returns/v25/*`), thay đổi ở `services/returns_receipts.py`, `engines/returns_intake.py`, `services/returns_sources.py`, `services/returns_reports.py`; kiểm thử `tests/test_returns_v25_{engine,ops,receiving,shopee}.py`. **Không thêm bảng mới, không sửa bảng cũ.** Quy tắc nghiệp vụ mô tả ở `06-returns.md` mục 10.
- **Bảng đối soát giao hoàn**: danh sách + đếm theo 11 trạng thái, cập nhật có `revision`, danh bạ (tạo / sửa / bật tắt, khóa ĐVVC|nhân viên|bưu cục|SĐT), phát lại thành công (xác nhận / mở lại). Dùng cột `delivery_*`, `redelivery_*`, `platform_return_reported*` của `ret2_case_extras` đã nhập; hồ sơ không đến từ V25 được tạo dòng extras trống khi ghi lần đầu.
- **Chỉ hoàn tiền**: dùng `refund_*` của extras; lịch sử ghi `ret2_v25_audit` (`Refund_Classification_History`, `event_id = refund-<operation_id>`).
- **Mẫu số / báo cáo**: dùng `ret2_denominators` (khóa phạm vi giống hệt V25, nên mẫu số nhập từ V25 dùng được ngay); bảng này hiện **trống** trong dữ liệu đã nhập nên mọi kỳ đang "chưa có mẫu số". Báo cáo tổng quan Hàng hoàn (`/api/returns/reports/overview`) đổi cách tính tỷ lệ: có mẫu số → V25, chưa có → số cũ + `denominator_missing`.
- **Lịch sử** của các thao tác mới ghi vào `ret2_v25_audit` (cùng bảng với lịch sử nhập) và `ret2_events` của hồ sơ; dữ liệu cá nhân trong ảnh chụp trước/sau được che theo `audit_dict`.
- **Nhận kiện** theo V25: không ca; quét theo mã vận đơn / mã vận đơn giao ban đầu (cả `v25_tracking_id` trong extras) / mã đơn / mã yêu cầu. Hồ sơ đã nhập từ V25 có "nhận theo mã vận đơn dùng chung" (một dòng sổ ở trạng thái cần xác minh) nay nhận được bằng bước xác nhận danh sách.
- **Chưa làm**: xác nhận phát lại bằng file (V25 `redelivery-import`), sửa nhận kho nhầm (chỉ admin V25), hậu mãi (phiếu hoàn tiền) trên API mới.
