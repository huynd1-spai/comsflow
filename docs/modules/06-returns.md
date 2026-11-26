# Phân hệ Hàng hoàn / Reverse Ops

Cập nhật 26/11/2026 theo logic của app hàng hoàn mà đội đang dùng (**app tham chiếu**, bản V2). Nơi hai bên khác nhau, ERP làm theo app tham chiếu.
**Lưu ý:** tài liệu của app tham chiếu chỉ xác nhận **17 migration đã chạy trên hệ thống thật**. Luồng vận hành mới (migration 020) là mã mới nhất; cần hỏi đội xem họ đang dùng bản này hay bản cũ hơn.

Mã nguồn: `backend/app/{models_returns.py, routers/returns.py, engines/returns*.py, services/returns*.py}`, `frontend/src/pages/returns/*`, `frontend/src/components/returns-*`.

## 1. Luồng
File nguồn của sàn → **hồ sơ** (một yêu cầu hoàn = một hồ sơ) → kho **nhận kiện** (sổ nhận thực tế) → **kiểm hàng** → quản lý **xử lý nội bộ** + **khiếu nại**. Hai việc chạy độc lập: kiện về trước khi có file vẫn được ghi nhận và ghép sau.

## 2. Màn hình

| Màn hình | Nội dung |
|---|---|
| Báo cáo & tỷ lệ hoàn `/returns` | Chỉ số vận hành theo ngày phát sinh (bấm để lọc hồ sơ), bảng theo hãng; tỷ lệ hoàn cùng kỳ, theo lý do / sản phẩm / kênh |
| Nhập dữ liệu | 3 loại file có ghép cột, đối chiếu và so khác biệt trước khi lưu; nguồn phụ từ module Đơn hàng; tạo thủ công; lịch sử nhập |
| Nhận kiện | Ca bắt buộc; súng quét / nhập tay / camera; 3 kiểu âm; chọn đúng hồ sơ khi mã trùng (quản lý); hoàn tác; **phiên bàn giao** (hãng, người giao, ảnh / biên bản) |
| Trạm kiểm đếm | Đếm từng SKU, 12 tình trạng, cả hồ sơ hoặc từng kiện; hướng xử lý và nhập lại kho; bằng chứng |
| Đối soát giao hoàn | "Chưa nhận – cần kiểm tra" (xuất Excel theo hãng, phân công tối đa 50 hồ sơ) · Sổ nhận thực tế (đối chiếu lại, ghép tay) · Lệch số lượng, đơn chưa có hồ sơ, mã dùng chung |
| Xử lý hậu mãi | Danh sách có lọc nhanh; chi tiết: nguồn, kiện, dòng hàng, xử lý nội bộ, nhiều khiếu nại, bằng chứng, lịch sử |
| Cấu hình | 12 tình trạng cố định (sửa tên, cho nhập kho, hướng mặc định); lý do hoàn |

## 3. Quy tắc nghiệp vụ

### 3.1 Nhập file nguồn
Loại: **Trả hàng – Hoàn tiền**, **Đơn giao thất bại**, **Danh sách kho đã nhận**. Chọn kênh, gian hàng, kho.
- Cột nhận theo **đúng tên đầy đủ** (không so một phần chuỗi); hai cột cùng nghĩa thì không tự chọn. Với TikTok, mã vận đơn hoàn lấy từ `Return Logistics Tracking ID`, **không bao giờ** lấy mã chiều đi `Original Logistics Tracking ID`; mỗi `Return Order ID` là một hồ sơ; SKU lấy từ Seller SKU / SKU ID, ngày lấy từ `Time Requested`.
- Đây là bản sửa **lỗi nghiêm trọng của trình đọc cũ** (lấy nhầm mã vận đơn chiều đi, gộp hai yêu cầu của một đơn, lấy tên sản phẩm làm SKU, ngày = hôm nay). Hồ sơ đã nhập bằng bản cũ nằm trong bảng cũ, không hiện nữa; **cần nhập lại file nguồn**.
- Mã dài ở dạng số đã mất chữ số (ký hiệu khoa học, số ≥ 10^15) bị từ chối.
- Định danh hồ sơ: (kênh, gian hàng, mã yêu cầu của sàn). Đơn giao thất bại dùng `DF:<mã đơn>`.
- Dòng trùng hệt bị bỏ qua; dòng mâu thuẫn hoặc lỗi → **không lưu một phần**. Xem trước có "dấu vân tay": dữ liệu đổi trước khi xác nhận → 409.
- Nhập lại file mới cập nhật nguồn, **không đụng việc kho đã làm**; file có thời điểm cập nhật của sàn cũ hơn bị từ chối; SKU vắng mặt trong file mới được giữ; đổi dòng hàng / mã sau khi kiểm → "cần kiểm lại".
- Nguồn phụ từ module Đơn hàng tạo hồ sơ `ORD:<đơn>` ở trạng thái "cần xác minh"; file của sàn thay thế hồ sơ tạm chưa được đụng tới.

### 3.2 Nhận kiện
Bắt buộc ca đang chạy đúng kho. Mọi kiện đến đều vào **sổ nhận thực tế** (mỗi kho một dòng đang hiệu lực cho một mã).

| Kết quả | Khi nào |
|---|---|
| Đã nhận | Đúng một kiện của một hồ sơ cần hàng về |
| Đã nhận trước đó | Kiện / mã đã có bằng chứng |
| Chờ file nguồn | Không hồ sơ nào có mã. **Không tạo hồ sơ giả** |
| Cần xác minh | Mã khớp nhiều hồ sơ; quản lý chọn, ghi chú ≥ 8 ký tự |

`request_id` chống ghi hai lần. Ghép tự động khi nguồn về: đúng mã, đúng kho (và shop nếu biết), đúng một ứng viên còn trống, hãng không mâu thuẫn; **giữ người và giờ nhận gốc**. Không ghép theo tên, ngày hay giá trị. Ghép tay: quản lý, lý do ≥ 8. File kho chỉ tạo bằng chứng; SKU trong file điền "số thực nhận" khi chưa kiểm, không thay cho kiểm chất lượng.
Hoàn tác: lý do ≥ 8; nhân viên kho chỉ lượt của mình trong 10 phút; bị chặn nếu đã có thao tác sau đó hoặc có bằng chứng độc lập.

### 3.3 Trạng thái hồ sơ (tính tự động)
Nghĩa vụ nhận hàng: *cần nhận / không cần / cần xác minh* (suy từ nguồn; quản lý xác minh được, quyết định đó giữ qua các lần nhập, nguồn mâu thuẫn thì gắn cờ).
Trạng thái chính: Đã nhận hoàn kho, Chưa nhận – cần kiểm tra, Đang trung chuyển, Nghi thất lạc, Đã xác nhận mất, Không cần hoàn kho, Khách chưa gửi hàng, Cần xác minh dữ liệu, Đã xử lý xong.
**Quá hạn** chỉ tính theo **ngày dự kiến hàng về do quản lý nhập**. Chỉ hoàn tiền không tính là hàng phải về.

### 3.4 Kiểm hàng
12 tình trạng: đủ, thiếu, hư hỏng, sai sản phẩm, kiện rỗng, bị tráo, mất tag, đã sử dụng, bẩn, rách, thiếu phụ kiện, khác. Phải đủ mọi SKU đang hoạt động (không có thì ghi 0). "Đủ" yêu cầu đúng số nguồn; "thiếu" cần ít nhất một SKU thiếu; "rỗng" mọi số bằng 0. Kiểm cả hồ sơ cần nhận đủ mọi kiện; kiểm riêng kiện thì hồ sơ "đã kiểm một phần" đến khi đủ. **Kiểm lại tự do**, lưu mọi lần.
Phần ERP thêm (không chặn luồng chính): chia tốt / hỏng / thiếu, hướng xử lý, **nhập lại kho** vào sổ tồn chung (không vượt số hàng tốt, không ghi trùng; khóa `return_restock2:`). Kiểm lại cho ít hàng tốt hơn số đã nhập thì **cảnh báo** để chỉnh tồn, không chặn.

### 3.5 Xử lý nội bộ và khiếu nại
Quản lý chuyển trạng thái xử lý tự do (11 trạng thái), trừ ba chốt: "Đã được bồi hoàn" cần khiếu nại có số tiền và ngày thực nhận; "Hoàn thành" cần không còn khiếu nại mở **và** đã kiểm đủ mới nhất, hoặc xác nhận không yêu cầu trả hàng. Mọi thay đổi cần ghi chú ≥ 8 ký tự; sửa đồng thời được chặn bằng `version`.
Mỗi hồ sơ có **nhiều khiếu nại**: trạng thái mở / đã gửi / thành công / không thành công / đã nhận tiền / đã đóng; ba số tiền tách biệt yêu cầu / chấp nhận / thực nhận (thực nhận cần ngày); lý do ≥ 8; bên chịu trách nhiệm, hạn, người theo dõi.
Bằng chứng: JPEG, PNG, WEBP, PDF, MP4, WEBM; kiểm nội dung đầu file; ≤ 50 MB; ≤ 40 tệp mỗi hồ sơ / phiên; lưu dưới `UPLOAD_DIR/returns/<workspace>/`.
Kiện: thêm mã, xác minh hãng, loại mã chưa nhận (file sau không tự thêm lại).

### 3.6 Báo cáo
- Vận hành: số hồ sơ theo từng nhóm, giá trị hàng cần kiểm / có vấn đề (đếm riêng hồ sơ chưa có giá trị), bồi thường thực nhận, theo hãng.
- Excel "chưa nhận cần kiểm tra": mỗi hãng một trang, 18 cột, 5 cột cuối tô vàng để hãng trả lời, mã giữ dạng văn bản, không có dữ liệu khách hàng, giá trị đơn ghi một lần.
- Tỷ lệ hoàn: **số hoàn ÷ số bán cùng kỳ** (giữ cách cũ, xem mục 8). Giá trị thiệt hại là ước tính theo giá vốn.

## 4. Phân quyền
`warehouse` (tương ứng `staff`): nhận kiện khi có ca; chỉ xem / kiểm / ghi chú / nhập kho hồ sơ **được phân công hoặc có kiện do mình nhận**; tải bằng chứng; phiên của mình; hoàn tác trong 10 phút. `accountant`: chỉ xem. `manager`, `admin`, `owner`: mọi thao tác. `viewer`: không có quyền.

## 5. Dữ liệu
Bảng mới `ret2_*` (conditions, cases, items, parcels, inspections, sessions, receipts, claims, events, media, imports, source_versions); `return_reasons` dùng lại. Bảng `return_*` cũ còn nguyên, không dùng, **không chuyển dữ liệu**. Không đụng dòng `stock_movements` cũ.

## 6. API chính (`/api/returns`)
`/config` · `/cases` (+ `/{id}`, `/inspection`, `/claims`, `/parcels`, `/items`, `/dispositions`, `/items/{item}/restock`) · `POST /assign` · `/receiving/{scan,undo,context,pending,recent}` · `/receipts` (+ `/{id}/verify`, `/reconcile`) · `/sessions` · `/media` · `/import/{preview,commit,history}`, `/import/orders/{preview,commit}` · `/reports/{overview,operations,needs-check.xlsx}` · `/reconcile` · `/summary`.

## 7. Liên kết
WMS (ca làm việc, nhận diện hãng, lịch nhân viên); Master Data (kho, hãng); Đơn hàng (nguồn phụ, đơn chưa có hồ sơ, số bán); Tài chính (giá vốn); sổ tồn kho chung (chỉ khi bấm nhập lại kho). Module Sản xuất **không còn ghi phiếu nhập sản xuất vào sổ tồn chung** (thay đổi của module đó), nên số tồn trong sổ chung có thể chỉ phản ánh một phần.

## 8. Khác app tham chiếu, chưa làm, chưa kiểm chứng
- **Chưa port:** tỷ lệ hoàn theo nhóm đơn bán gắn đúng đơn + SKU; quy tắc nhóm lý do cấu hình được (hiện cố định trong mã); loại bỏ / khôi phục một đợt nhập; lưu file nguồn gốc; từ chối XLSX chứa công thức.
- **ERP thêm:** nguồn phụ từ đơn hàng, thêm dòng SKU tay, chia tốt / hỏng, hướng xử lý và nhập lại kho.
- Hồ sơ chưa xác định kho nhận được ở bất kỳ kho nào.
- **File hoàn TikTok thật chưa được thử** (chỉ file tổng hợp theo tên cột); **chưa có mẫu file hoàn Shopee** (dùng ghép cột tay).
- Chưa thử: súng quét thật, camera trên điện thoại (Safari iPhone không hỗ trợ `BarcodeDetector`), âm thanh, tải video lớn, vai trò nhân viên kho trên giao diện (đã test qua API).
- Mặc định do bên điều phối chọn, **chưa được chủ sản phẩm duyệt:** ca và quyền theo app tham chiếu; quy tắc quá hạn; giữ nhập lại kho và đối soát đơn hàng làm phần thêm; không chuyển dữ liệu cũ.

## 9. Kiểm thử và dữ liệu demo
`tests/test_returns_engine.py`, `tests/test_returns.py` (PostgreSQL thật).
`uv run python scripts/seed_returns.py --api <địa chỉ API>`: 10 yêu cầu hoàn TikTok giả lập, nhận và kiểm một phần, nhập lại kho, một khiếu nại, một hồ sơ quá hạn, một kiện chưa có nguồn. Chạy lại không tạo trùng.
