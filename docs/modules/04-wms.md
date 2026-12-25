# Phân hệ Kho vận / WMS xuất kho

Cập nhật 26/11/2026 theo logic của app kho mà đội đang dùng (gọi là **app tham chiếu**). Nơi hai bên khác nhau, ERP làm theo app tham chiếu, kể cả các migration 018–020.
**Lưu ý:** tài liệu của app tham chiếu chỉ xác nhận **17 migration đã chạy trên hệ thống thật**; "quét trước, nhập file sau" (018–019) và vận hành hàng hoàn (020) là mã mới nhất, chưa chắc đội đang dùng.

Mã nguồn: `backend/app/{models_wms.py, routers/wms.py, engines/wms*.py, services/wms*.py}`, `frontend/src/pages/wms/*`, `frontend/src/components/wms-*`.

## 1. Phạm vi

Đơn cần xuất đi vào hệ thống bằng file → nhân viên kho quét khi xuất → gom kiện bàn giao cho đơn vị vận chuyển → đối soát theo **vận đơn và ngày cần xuất**.

Không làm: API thật với đơn vị vận chuyển / sàn; trừ cộng tồn kho (không ghi `StockMovement`); đổi trạng thái đơn hàng; in tem; tự bàn giao; hoàn tác một lượt quét.

## 2. Màn hình

| Màn hình | Nội dung |
|---|---|
| Quét vận đơn `/wms` | Chọn kho (bắt buộc), ca, tùy chọn "chỉ nhận hãng". Hai chế độ: **súng quét USB/Bluetooth** (đọc phím vật lý, ô chỉ đọc, nên bộ gõ tiếng Việt không làm hỏng mã) và nhập tay. Camera, âm thanh, rung. Lượt chưa rõ kết quả có nút "Gửi lại an toàn". Kết quả lớn kèm sản phẩm của đơn và lần quét đầu |
| Danh sách vận đơn | Lọc (chưa tít, chờ bàn giao, ngoại lệ, chặn, cần kiểm tra…), thêm tay, sửa, hủy, xóa, **chặn / mở / điều chỉnh có lý do**, sản phẩm, lịch sử quét, CSV |
| Đối soát xuất kho | **Theo vận đơn** (mặc định, theo ngày cần xuất; chọn kiện đã tít để tạo phiếu bàn giao) · **Theo file nguồn** (đối soát từng file tem, loại bỏ / khôi phục) · **Ngoại lệ** · **Nhật ký quét** · **Theo đơn hàng** (đối soát đơn của module Đơn hàng, giữ từ bản trước) |
| Bàn giao vận chuyển | Phiếu `BG-YYYYMMDD-###`: tạo rỗng rồi quét vào, hoặc tạo từ kiện đã chọn; xác nhận; hủy (lý do ≥ 8 ký tự); in |
| Báo cáo | Tiến độ theo ngày cần xuất (sàn, hãng, năng suất nhân viên, theo giờ) và thống kê lượt quét, bàn giao, hãng chậm |
| Nhân viên & ca | Hồ sơ, ca mẫu, lịch tuần |
| Nhập dữ liệu | **Tem PDF** (nhiều file), **file đơn hàng đầy đủ 13 cột** (ghép cột, lưu mẫu), **danh sách rút gọn 4 cột**, tiền tố mã, hủy kiện nhập từ file quá hạn, xuất CSV |

## 3. Quy tắc nghiệp vụ

### 3.1 Mã vận đơn
Cắt khoảng trắng và ký tự điều khiển, viết hoa. QR dạng JSON lấy `tracking_code` / `tracking_number` (chỉ nhận chuỗi). Hợp lệ: `^[A-Z0-9][A-Z0-9._-]{3,79}$`. Ký tự tiếng Việt bị từ chối (thường do bộ gõ).
Khác app tham chiếu: ERP bỏ cả khoảng trắng **bên trong** mã.

### 3.2 Ca làm việc
Quét xuất (và nhận hàng hoàn) bắt buộc có **ca đang chạy, đúng kho, của chính tài khoản**. Ca = một dòng lịch (ngày + ca mẫu + kho) của hồ sơ nhân viên gắn tài khoản; giờ kết thúc nhỏ hơn hoặc bằng giờ bắt đầu thì sang ngày hôm sau.
**"Mở ca cho tôi"** (Quản lý trở lên): ca từ bây giờ đến hết ngày Việt Nam; tự tạo hồ sơ nhân viên nếu chưa có; bấm lại trả ca đang chạy. Ca nhanh không hiện trong danh sách ca mẫu.

### 3.3 Phân loại lượt quét (kiểm theo đúng thứ tự)

| # | Điều kiện | Kết quả | Vào hàng đợi ngoại lệ |
|---|---|---|---|
| 1 | Mã sai định dạng | `invalid` | không |
| 2 | Chưa có vận đơn nguồn | `pending` – "Đã lưu, chờ file đối soát"; **không tạo vận đơn, không tính là đã tít** | có |
| 3 | Đã từng quét (kể cả sau đó bị hủy / chặn) | `duplicate` | không |
| 4 | Đã hủy | `cancelled` | có |
| 5 | Đang chặn / cần kiểm tra | `blocked` | có |
| 6 | Vận đơn của kho khác | `warehouse_mismatch` | có |
| 7 | Có chọn "chỉ nhận hãng" và khác hãng | `carrier_mismatch` | có |
| 8 | Còn lại | `ok` → Đã tít | không |

Chống trùng: mỗi lượt có `request_id` (gửi lại cùng nội dung trả đúng kết quả cũ; nội dung hoặc người khác → 409); khóa theo mã vận đơn; chỉ mục duy nhất "mỗi vận đơn một lượt thành công". Lượt quét không bao giờ bị sửa. Đóng ngoại lệ cần lý do ≥ 8 ký tự và **không** xác nhận xuất kho.

### 3.4 Quét trước, nhập file sau
Khi một nguồn được lưu (PDF, file đầy đủ, danh sách, thêm tay), các lượt `pending` cùng mã được ghép nếu **đúng kho**, đúng hãng đã chọn lúc quét (nếu có), vận đơn không bị chặn / hủy. Lượt **sớm nhất** thành "đã tít" với đúng giờ, người, ca ban đầu; các lượt sau thành "trùng". Kết quả ghép nằm ở bảng riêng, lượt gốc giữ nguyên; ngoại lệ tự đóng; không tự bàn giao.

### 3.5 Trạng thái và điều chỉnh
`Chờ quét → Đã tít → (trong phiếu nháp: Chờ bàn giao) → Đã bàn giao`; ngoài ra `Đã hủy`, và cờ giữ `Chặn xuất kho` / `Cần kiểm tra`.
Điều chỉnh tay (lý do ≥ 8): không áp dụng cho kiện đã bàn giao hoặc đang trong phiếu; không đặt "đã tít" khi chưa từng quét; không đưa kiện đã quét về "chờ quét". Xóa chỉ cho kiện mới, chưa quét, không thuộc file nguồn hay lịch sử bàn giao.

### 3.6 Nhận diện hãng
Thứ tự: hãng đã xác minh → tên hãng trong file → tiền tố cấu hình (dài nhất) → mẫu mã (J&T `85/86`+10 số, SPX `SPXVN`+11 số+1 chữ, BEST `TTVN`, GHN `VNGH`+11 số hoặc `G`+7, Viettel Post `VTPVN`+10 số). Mẫu mã không bao giờ tạo ra hãng chưa có trong Master Data. Tên hãng lạ trong file được giữ nguyên văn. Với mã chưa có nguồn, hãng chỉ là **gợi ý**.

### 3.7 Nguồn đơn cần xuất
**Tem PDF** (Shopee: SPX, GHN; TikTok: J&T, BEST):
- Số kiện = số mã vận đơn duy nhất. Trang tem lặp được đếm riêng; trang sản phẩm tiếp theo chỉ ghép vào tem ngay trước có cùng mã đơn.
- Bất kỳ trang nghi ngờ, hoặc file có nhiều hãng / sàn → **không lưu gì**.
- Chọn kho, gian hàng, ngày cần xuất; sàn và hãng đọc từ tem (chọn khác bị từ chối). Hãng phải có trong Master Data.
- Vận đơn đã có mà khác mã đơn / kho / hãng / sàn / shop → chặn cả file; trường đang trống thì được điền thêm.
- Lưu lại cùng file cùng thông tin → dùng lại nguồn cũ; khác thông tin hoặc đã loại bỏ → 409. Loại bỏ chỉ ẩn nguồn, không đụng vận đơn.
- Đối soát theo file: dự kiến, đã tít, chưa tít, đã bàn giao, ngoại lệ; phân biệt "đã tít đủ" với "đã bàn giao đủ"; ghi nhận kiện đã quét / bàn giao **trước** khi lưu file.
- Giới hạn 50 MB, 3.000 trang. PDF ảnh hoặc khóa mật khẩu không đọc được. Đọc chữ bằng thư viện **pypdfium2**.

**File đầy đủ (13 cột):** một dòng = một sản phẩm của một kiện; ngày `YYYY-MM-DD`; trạng thái `pending|awaiting_scan|cancelled|blocked`; tối đa 10.000 dòng. Một dòng lỗi / mâu thuẫn loại **cả đơn**. Từ chối khi: kho chưa có trong Master Data; thiếu kiện của đơn đã tồn tại; mã vận đơn thuộc đơn khác; kiện đã quét mà đổi hãng / kho hoặc chuyển hủy / chặn. Nhập lại thay danh sách sản phẩm (không cộng dồn), giữ lịch sử quét.
**Cần biết (giống app tham chiếu):** với kiện **chưa quét**, trạng thái trong file mới thay trạng thái hiện tại, nên nhập lại có thể **mở một kiện đã chặn hoặc đã hủy bằng tay** nếu file ghi `awaiting_scan`.

**Danh sách rút gọn:** Mã vận đơn (bắt buộc), Mã đơn, ĐVVC, Ngày cần xuất; chọn kho cho kiện mới. Không bao giờ hạ trạng thái. Ô số Excel đã mất chữ số bị từ chối.

### 3.8 Bàn giao
Chỉ nhận kiện đã tít, không bị giữ, chưa trong phiếu khác, cùng hãng và kho. Tạo từ danh sách chọn: một kiện sai thì không tạo phiếu. Xác nhận theo danh sách kiện; **số đếm của vận chuyển là tùy chọn** (phần ERP giữ thêm), nếu nhập và lệch thì bắt buộc ghi chú. Phiếu đã xác nhận không sửa được. Lịch sử thành viên phiếu được lưu cả khi gỡ kiện hoặc hủy.

### 3.9 Số liệu
Theo ngày cần xuất (kiện không có ngày tính theo ngày tạo): *hợp lệ* = không hủy, không bị giữ; tỷ lệ tít = đã tít hợp lệ / hợp lệ; tỷ lệ bàn giao tương tự; không có kiện hợp lệ thì hiển thị "chưa đủ dữ liệu". Lượt quét tính theo thời điểm quét và kết quả **sau ghép**; chia 4 nhóm: thành công, trùng, chờ đối soát, lỗi.
Cảnh báo BI: tồn chưa bàn giao > 24 giờ, mã chờ đối soát > 24 giờ, phiếu lệch, đơn > 48 giờ chưa xuất.

## 4. Phân quyền
Vai trò `staff` của app tham chiếu tương ứng `warehouse`. Giới hạn đặt trong router của module, không đổi bảng vai trò chung.

| Việc | warehouse | accountant | manager, admin, owner |
|---|---|---|---|
| Quét, xem lượt của mình, chọn kho / hãng | được (cần được phân ca) | không quét | được |
| Danh sách, đối soát, báo cáo, bàn giao (xem), ca | không | xem | được |
| Nhập nguồn, sửa, điều chỉnh, bàn giao, đóng ngoại lệ, ca, mở ca | không | không | được |

`viewer` không có quyền.

## 5. Dữ liệu
Bảng mới (tiền tố `wms2_`, tên chỉ mục mới) để `create_all` chạy trên cơ sở dữ liệu cũ mà không sửa hay xóa gì: `wms2_shipments`, `wms2_order_items`, `wms2_scan_logs`, `wms2_scan_reconciliations`, `wms2_exceptions`, `wms2_handovers`, `wms2_handover_items`, `wms2_manifests`, `wms2_manifest_items`, `wms2_import_templates`. Dùng lại `wms_staff`, `wms_shifts`, `wms_shift_assignments`.
Bảng `wms_shipments`, `wms_scan_logs`, `wms_handovers` cũ còn nguyên nhưng không dùng nữa: **dữ liệu WMS cũ không hiện trên giao diện** (không chuyển dữ liệu lịch sử).

## 6. API chính (`/api/wms`)
`POST /scan` · `GET /scan/context`, `/scan/recent`, `/scans` · `GET /exceptions`, `POST /exceptions/{id}/resolve` · `/shipments` (+ `/import`, `/{id}`, `/{id}/adjust`, `/{id}/cancel`) · `POST /import/orders`, `GET|PUT /import/templates`, `GET /import/template` · `/manifests` (+ `/preview`, `/{id}`, `/{id}/archive`, `/{id}/restore`) · `/handovers` (+ `/{id}/scan|confirm|cancel`) · `GET /dashboard`, `/reconcile`, `/stats` · `/staff`, `/shifts`, `POST /shifts/start-self`, `/schedule` · `POST /tasks/cancel-stale-imports` · `/warehouses`, `/carriers`.

## 7. Liên kết
Master Data (kho, đối tác loại đơn vị vận chuyển + `extra.tracking_prefixes`, `extra.aliases`); Đơn hàng (đối soát theo đơn); Hàng hoàn (dùng chung ca và nhận diện hãng). Lối tắt khai báo ở `RELATED` trong `lib/apps.ts`.

## 8. Kiểm thử và dữ liệu demo
- `tests/test_wms_engine.py`, `test_wms.py`, `test_wms_reports.py` (PostgreSQL thật; PDF tổng hợp tạo bởi `tests/pdf_fixture.py`).
- `uv run python scripts/seed_wms.py --api <địa chỉ API>`: kho, hãng, nhân viên, ca, "mở ca", 25 kiện cần xuất hôm nay, một lượt quét trước được ghép, một mã còn chờ, một kiện bị chặn, 3 phiếu bàn giao.
- Giao diện: `tsc` và `vite build`; đã duyệt trên trình duyệt với dữ liệu seed (không lỗi console; quét thử bằng phím giả lập ở chế độ súng quét).

## 9. Mặc định do bên điều phối chọn, **chưa được chủ sản phẩm duyệt**
Mã lạ giữ "chờ đối soát"; ca và quyền của nhân viên kho theo app tham chiếu; giữ đối chiếu số kiện, đối soát theo đơn hàng như phần thêm; đối soát theo danh sách vận đơn là màn chính; không chuyển dữ liệu cũ.

## 10. Giới hạn và chưa kiểm chứng
- **Trình đọc PDF chưa được thử với tem thật**, chỉ với PDF tổng hợp. Cần thử file thật của cả 4 hãng trước khi dùng chính thức.
- Chưa thử: súng quét thật, bộ gõ UniKey/EVKey thật, camera trên điện thoại, âm thanh, rung, bản in phiếu.
- Camera dùng `BarcodeDetector` của trình duyệt (không thêm thư viện): **không chạy trên Safari iPhone** và một số trình duyệt máy tính. App tham chiếu có bộ giải mã dự phòng.
- Chưa port: dọn dữ liệu cũ theo lịch, tác vụ nền cho file rất lớn, lưu file PDF gốc.
- Chưa có test giao diện tự động.
