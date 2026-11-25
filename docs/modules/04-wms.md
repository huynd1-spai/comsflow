# Phân hệ Kho vận / WMS Xuất kho — báo cáo cho chủ sản phẩm

Nguồn: đọc lại mã trong `backend/app/{models_wms.py, routers/wms.py, engines/wms*.py, services/wms*.py}`, `backend/tests/test_wms*.py`, `backend/scripts/seed_wms.py` và `frontend/src/pages/wms/*`, `frontend/src/components/wms-*`.
Chỗ nào chưa tự tay chạy/kiểm chứng sẽ ghi **[chưa kiểm chứng]**.

## 1. Mục tiêu & phạm vi

Mục tiêu: nhân viên kho quét mã vận đơn khi xuất hàng, gom kiện bàn giao cho đơn vị vận chuyển (DVVC), và quản lý đối soát được "đơn nào đã ra khỏi kho, kiện nào còn tồn, kiện nào lệch".
Vị trí trong luồng: Marketing → Đơn hàng đa kênh → **Xuất kho/WMS** → Hàng hoàn → Tài chính.

| Mục trong mindmap | Đã làm | Màn hình (menu) |
|---|---|---|
| Quét vận đơn | Quét bằng súng/bàn phím, kết quả xanh/vàng/đỏ, bộ đếm, 20 lượt gần nhất, chế độ quét kèm mã đơn | Quét vận đơn |
| Danh sách vận đơn | Danh sách + lọc + phân trang, thêm tay, sửa/hủy/xóa, xuất CSV | Danh sách vận đơn |
| Đối soát xuất kho | Đơn chưa xuất kho, vận đơn không có đơn, tồn chưa bàn giao, phiếu lệch, quét trùng | Đối soát xuất kho |
| Bàn giao vận chuyển | Phiếu BG-YYYYMMDD-###, quét kiện vào phiếu, xác nhận với số kiện DVVC nhận, in phiếu | Bàn giao vận chuyển |
| Báo cáo & thống kê | Biểu đồ + bảng theo ngày/nhân viên/ca/DVVC/kho, tỷ lệ trùng, ĐVVC chậm | Báo cáo & thống kê |
| Nhân viên & ca làm việc | Nhân viên, ca, lịch ca theo tuần | Nhân viên & ca làm việc |
| Nhập dữ liệu / tác vụ dữ liệu | Nhập XLSX/CSV có xem trước, file mẫu, tiền tố mã theo DVVC, tác vụ hủy hàng loạt, xuất CSV | Nhập dữ liệu / tác vụ dữ liệu |

**Không làm (chủ ý):** kết nối API thật với DVVC/sàn (mọi dữ liệu đến từ quét tay hoặc file đã nhập); trừ/cộng tồn kho (không ghi `StockMovement`); tự đổi trạng thái đơn hàng; in tem/nhãn vận đơn; chỉ ra *kiện cụ thể* nào bị thiếu khi bàn giao lệch (chỉ ghi số lượng lệch); hoàn tác một lượt quét (theo yêu cầu — chỉ hủy vận đơn).

## 2. Màn hình & chức năng

Kỳ thời gian lấy từ bộ chọn kỳ ở thanh trên (không có bộ chọn riêng). Người chỉ có quyền xem thấy thông báo "Bạn chỉ có quyền xem…" và không có nút ghi.

### 2.1 Quét vận đơn (`/wms`)
- Tiêu đề phụ hiện nhân viên và ca hôm nay (nếu tài khoản đã gắn hồ sơ nhân viên và được phân ca), nếu không: "Tài khoản … (chưa gắn hồ sơ nhân viên)" / "Hôm nay chưa được phân ca".
- Ô chọn **Kho đang quét** (nhớ lại lần sau; chưa chọn → cảnh báo "vận đơn sẽ không ghi nhận kho"), các tùy chọn: *Quét kèm mã đơn hàng*, *Tạo mới nếu chưa có vận đơn* (mặc định bật), *Âm báo* bật/tắt.
- Ô quét tự focus; gõ/quét rồi **Enter** → ô được xóa ngay và focus lại; mã quét nhanh được xếp hàng xử lý tuần tự. Chế độ kèm mã đơn: Enter ở ô "mã đơn hàng" chuyển sang ô "mã vận đơn", Enter ở ô thứ hai mới ghi nhận.
- **Biểu ngữ kết quả cỡ lớn** (kèm bíp WebAudio nếu bật):
  | Kết quả | Màu | Tiêu đề |
  |---|---|---|
  | `ok` | xanh | ĐÃ QUÉT XUẤT KHO |
  | `ok_new` | vàng | ĐÃ TẠO MỚI · CHƯA GẮN ĐƠN |
  | `duplicate` | vàng | QUÉT TRÙNG (kèm lần quét đầu: giờ, người, ca) |
  | `rejected` | đỏ | BỊ TỪ CHỐI (vận đơn đã hủy) |
  | `not_found` | đỏ | KHÔNG TÌM THẤY (chỉ khi tắt "Tạo mới…") |
  Mất kết nối → biểu ngữ đỏ "LỖI · CHƯA GHI NHẬN … hãy quét lại".
- 4 bộ đếm hôm nay (giờ Việt Nam): Đã quét, Quét trùng, Bị từ chối/không thấy, Của tôi. Bảng **20 lượt quét gần nhất (cả kho)** tự làm mới mỗi 15 giây.

### 2.2 Danh sách vận đơn (`/wms/shipments`)
- 4 ô đếm theo trạng thái (theo bộ lọc). Lọc: trạng thái (chọn nhiều), tìm (mã vận đơn / mã đơn / tên DVVC), DVVC, kho, "Chỉ vận đơn chưa gắn đơn", "Mọi thời gian" (mặc định lọc theo kỳ: ngày quét, hoặc ngày tạo nếu chưa quét). 50 dòng/trang.
- **Thêm vận đơn**: mã (bắt buộc), DVVC (trống = tự nhận theo tiền tố), kho, mã đơn + kênh, ghi chú.
- **Xuất CSV (theo bộ lọc)**: tải mọi trang khớp bộ lọc (tối đa 20.000 dòng), file có BOM cho Excel.
- Bấm dòng → **ngăn chi tiết**: thông tin, lịch sử quét, nút *Sửa ghi chú / liên kết đơn*, *Hủy vận đơn* (hộp thoại xác nhận, lý do tùy chọn), *Xóa* (chỉ vận đơn "Đã tạo" chưa từng quét).

### 2.3 Đối soát xuất kho (`/wms/reconcile`)
- Ô "Tồn chưa bàn giao quá [24] giờ" (1–2160). 8 ô tóm tắt: đơn cần xuất kho, tỷ lệ đã quét, đơn chưa có vận đơn quét (và số quá 48 giờ), tỷ lệ đã bàn giao, vận đơn quét chưa có đơn, tồn > N giờ, kiện chênh lệch, tỷ lệ quét trùng.
- 5 bảng: (1) Đơn chưa có vận đơn quét xuất kho — nhắc đơn quá 48 giờ bằng nền hồng, link số đơn sang Danh sách đơn của kênh, link "Tạo vận đơn" mở form thêm vận đơn đã điền sẵn mã đơn, nút **Xuất đơn chưa xuất kho** (CSV); (2) Vận đơn đã quét nhưng chưa có đơn hàng; (3) Đã quét nhưng chưa bàn giao quá N giờ; (4) Phiếu bàn giao có chênh lệch (link sang phiếu); (5) Mã vận đơn bị quét trùng. Mỗi bảng hiển thị tối đa 500 mục, cũ nhất trước.

### 2.4 Bàn giao vận chuyển (`/wms/handovers`)
- **Danh sách**: lọc trạng thái, DVVC; cột số phiếu, DVVC, kho, trạng thái, đã quét, VC nhận, chênh lệch. **Tạo phiếu bàn giao**: DVVC (bắt buộc), kho (tùy chọn), ghi chú → mở ngay màn quét.
- **Màn làm việc của một phiếu**: ô quét mã vận đơn (Enter = thêm), biểu ngữ kết quả (xanh "ĐÃ THÊM VÀO PHIẾU" / vàng "ĐÃ CÓ TRONG PHIẾU" / đỏ "KHÔNG THÊM ĐƯỢC" / đỏ "KHÔNG TÌM THẤY"), bảng kiện (nút thùng rác gỡ kiện khi phiếu còn mở), **Hủy phiếu** (hộp thoại nói rõ kiện được trả về "Đã quét xuất kho"), **Xác nhận bàn giao**, **In phiếu**.
- **Hộp thoại xác nhận**: hiện số đã quét, ô "Số kiện vận chuyển thực nhận" (mặc định = đã quét), dòng báo khớp / "Chênh lệch ±N kiện … Bắt buộc ghi chú lý do"; nút xác nhận bị khóa khi lệch mà chưa có ghi chú.
- Phiếu đã xác nhận/đã hủy: chỉ xem. In phiếu dùng `window.print()` với bố cục in riêng (bản nháp ghi "BẢN NHÁP (CHƯA XÁC NHẬN)"; hai ô ký tên) **[chưa xem bản in thật]**.

### 2.5 Báo cáo & thống kê (`/wms/reports`)
6 ô chỉ số; biểu đồ cột chồng theo ngày; đường tỷ lệ trùng theo ngày; cột theo nhân viên, ca, kho, DVVC (đã bàn giao/chưa); bảng chi tiết; bảng "ĐVVC chậm nhất" (tồn chưa bàn giao hiện tại); nút **Xuất CSV**.

### 2.6 Nhân viên & ca làm việc (`/wms/staff`)
Ba tab: **Lịch ca tuần** (lưới nhân viên × T2–CN; chọn "+ ca" để thêm, dấu × để bỏ; điều hướng tuần; chọn kho gán cho phân ca mới), **Nhân viên** (mã, tên, điện thoại, tài khoản đăng nhập, Đang làm/Ngừng; thêm/sửa/xóa), **Ca làm việc** (tên, giờ bắt đầu/kết thúc, "qua đêm" nếu giờ kết thúc nhỏ hơn). Chỉ Owner/Admin/Quản lý thấy nút ghi.

### 2.7 Nhập dữ liệu / tác vụ dữ liệu (`/wms/data`)
1. **Nhập vận đơn từ file** (3 bước: Chọn file → Xem trước → Hoàn tất), nút **Tải file mẫu**. Xem trước hiện số dòng, sẽ tạo / cập nhật / bỏ qua / lỗi, bảng lỗi theo dòng, 300 dòng xem trước; chỉ nút "Xác nhận nhập N dòng" mới ghi.
2. **Tiền tố mã vận đơn theo DVVC** (sửa tại chỗ, nút Lưu — chỉ manager+).
3. **Hủy vận đơn nhập từ file chưa quét quá N ngày**: Xem trước số lượng → "Hủy N vận đơn…" → hộp thoại xác nhận.
4. **Xuất CSV** vận đơn theo trạng thái.

## 3. Logic nghiệp vụ

### 3.1 Chuẩn hóa mã vận đơn
Bỏ mọi khoảng trắng/ký tự điều khiển, viết HOA, tối đa 80 ký tự. Ví dụ `"  spx vn 012\t345 "` → `SPXVN012345`. Mã duy nhất trong mỗi workspace. Lỗi: "Mã vận đơn trống." / "Mã vận đơn dài quá 80 ký tự." (422).

### 3.2 Máy trạng thái vận đơn
`Đã tạo (created)` → quét → `Đã quét xuất kho (scanned)` → xác nhận phiếu → `Đã bàn giao (handed_over)`; `Đã hủy (cancelled)` từ created/scanned.

| Hành động | Điều kiện | Lỗi người dùng thấy |
|---|---|---|
| Quét xuất kho | created → scanned | — |
| Quét lại | scanned/handed_over → **không đổi trạng thái**, ghi log "duplicate" | "Đã quét lúc HH:MM dd/mm bởi <tên>" (+ "; đã bàn giao (BG-…)") |
| Quét vận đơn hủy | cancelled → rejected | "Vận đơn đã bị hủy: không được xuất kho." |
| Quét mã lạ | tạo mới scanned, đánh dấu *chưa gắn đơn* (nếu không nhập mã đơn); hoặc not_found nếu tắt tạo mới | "Vận đơn chưa có trong hệ thống: đã tạo mới và ghi nhận quét (chưa gắn đơn hàng)." / "Không tìm thấy vận đơn trong hệ thống." |
| Hủy | chưa bàn giao và không nằm trong phiếu | "Vận đơn đã hủy." / "Vận đơn đã bàn giao cho vận chuyển, không thể hủy." / "Vận đơn đang nằm trong phiếu bàn giao: hãy gỡ khỏi phiếu trước khi hủy." |
| Xóa | chỉ created và chưa từng quét | "Chỉ xóa được vận đơn mới tạo và chưa từng quét; vận đơn khác hãy Hủy để giữ lịch sử." |
| Sửa | không sửa được vận đơn đã hủy; không đổi DVVC khi vận đơn đã nằm trong phiếu | "Vận đơn đã hủy không thể sửa." / "Vận đơn đang/đã nằm trong phiếu bàn giao: không đổi được đơn vị vận chuyển." |

Sửa/hủy/xóa dùng **version**: lệch → 409 "Vận đơn đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu." Hai máy quét cùng một mã mới cùng lúc → chỉ một cái "ok_new", các cái còn lại "duplicate" (có test).

### 3.3 Nhận diện DVVC theo tiền tố
Lấy từ Master Data > Đối tác loại DVVC, trường `extra.tracking_prefixes` (cấu hình ở màn 2.7). Tiền tố **dài nhất** khớp thắng; nếu hai DVVC cùng tiền tố dài nhất → không đoán. Ví dụ: SPX → "SPX", SPXI → "SPX Instant": `SPXI99` → SPX Instant, `SPXVN1` → SPX; nếu GHN và "Khác" cùng tiền tố `GHN` thì `GHN1` → không đoán.

### 3.4 Gán nhân viên & ca khi quét
Mỗi lượt quét ghi tài khoản, nhân viên (hồ sơ có `user_id` = tài khoản, đang làm) và ca của **ngày hôm nay**. Nếu có nhiều ca: ưu tiên ca đang diễn ra (ca qua đêm 22:00–06:00 tính cả sau nửa đêm), rồi ca cùng kho, rồi ca đầu tiên. Ví dụ ca sáng 07–15 và ca đêm 22–06, lúc 23:30 → ca đêm; lúc 03:00 → ca đêm; lúc 18:00 → không ca nào chứa → lấy ca đầu tiên. Không có hồ sơ nhân viên → ghi tên tài khoản, ca trống.

### 3.5 Phiếu bàn giao
- Trạng thái: `Đang mở (open)` → `Đã xác nhận (confirmed)` hoặc `Đã hủy (cancelled)`. Số phiếu `BG-YYYYMMDD-###` đếm theo ngày VN, ví dụ phiếu thứ 3 ngày 25/11/2026 = `BG-20261125-003` (phiếu hủy vẫn chiếm số).
- Tạo phiếu bắt buộc chọn DVVC: "Cần chọn đơn vị vận chuyển cho phiếu bàn giao."
- Thêm kiện (quét vào phiếu) — lý do bị từ chối (kết quả "rejected", HTTP 200):
  | Tình huống | Thông báo |
  |---|---|
  | Vận đơn chưa quét xuất kho | "Vận đơn chưa được quét xuất kho." |
  | Đã hủy | "Vận đơn đã bị hủy." |
  | Đã bàn giao | "Vận đơn đã bàn giao (BG-…)." |
  | Đang trong phiếu khác | "Vận đơn đang nằm trong phiếu bàn giao BG-…." |
  | Khác DVVC | "Vận đơn thuộc đơn vị vận chuyển khác (…), không khớp với phiếu (…)." |
  | Khác kho (khi cả hai có kho) | "Vận đơn được quét ở kho khác với kho của phiếu bàn giao." |
  | Mã không tồn tại (`not_found`) | "Không tìm thấy vận đơn … : hãy quét xuất kho trước." |
  | Đã có trong phiếu này (`duplicate`) | "Vận đơn … đã có trong phiếu này." |
  Kiện chưa có DVVC sẽ nhận DVVC của phiếu. Gỡ kiện (khi phiếu mở) chỉ trả kiện về "Đã quét xuất kho".
- **Xác nhận**: `chênh lệch = số kiện DVVC nhận − số kiện đã quét trong phiếu`. Ví dụ: quét 8 kiện, DVVC đếm 7 → chênh lệch **−1**, bắt buộc ghi chú; DVVC đếm 8 → 0, không cần ghi chú; DVVC đếm 9 → **+1**, cần ghi chú. Lỗi (422): "Phiếu bàn giao chưa có vận đơn nào." / "Số kiện vận chuyển thực nhận phải là số nguyên không âm." / "Số kiện thực nhận lệch với số kiện đã quét: bắt buộc ghi chú lý do chênh lệch." Xác nhận chuyển mọi kiện sang "Đã bàn giao" và ghi giờ bàn giao.
- **Bất biến**: phiếu đã xác nhận/hủy không sửa, không quét thêm, không gỡ kiện, không xác nhận/hủy lại → 409 "Phiếu bàn giao BG-… đã xác nhận: không thể thay đổi." (hoặc "đã hủy").
- **Chống xác nhận số cũ**: mỗi lần thêm/gỡ kiện làm tăng version của phiếu; nếu bạn mở hộp thoại xác nhận rồi đồng nghiệp thêm kiện, xác nhận bị 409 "Phiếu bàn giao đã được thay đổi ở nơi khác (có thể vừa thêm/gỡ vận đơn). Hãy tải lại."
- Hủy phiếu mở: kiện được thả về "Đã quét xuất kho".

### 3.6 Đối soát xuất kho
- **Đơn cần xuất kho** = đơn trong kỳ của TikTok, Shopee (từ file đã nhập), bán lẻ, sỉ, nội bộ có trạng thái **không** phải Nháp / Đã hủy / Hoàn-trả. Có thể lọc kênh (`channels`).
- **Khớp**: mã đơn/số đơn của đơn trùng `order_ref` hoặc `order_number` của vận đơn (không phân biệt hoa thường), hoặc mã vận đơn nằm trong cột "Mã vận đơn" của file Shopee Order.all (tra ngược 30 ngày trước kỳ). Đơn được coi là **đã xuất kho** nếu có ít nhất một vận đơn ở trạng thái Đã quét/Đã bàn giao; vận đơn "Đã tạo" chỉ gắn nhãn "Đã có vận đơn, chưa quét"; vận đơn đã hủy bị bỏ qua.
- **Tuổi đơn** = giờ hiện tại − 00:00 (giờ VN) của ngày đơn. Ví dụ đơn ngày hôm qua, bây giờ 12:00 → 36,0 giờ (không bị tô đỏ); đơn 2 ngày trước → ≥ 48 giờ; chỉ **> 48 giờ** mới tính vào "quá 48 giờ". Hiển thị ≥ 48 giờ dưới dạng "N ngày M giờ".
- **Tỷ lệ**: tỷ lệ đã quét = đơn đã xuất / đơn cần xuất. Ví dụ 6 đơn, 5 có vận đơn quét → 5/6 = **83,3%**. Tỷ lệ đã bàn giao = kiện bàn giao / kiện quét trong kỳ (10/19 = 52,6%). Tỷ lệ trùng = lượt quét "duplicate" / tổng lượt quét trong kỳ (1/20 = 5%). Tỷ lệ chưa có đơn = vận đơn quét không có đơn / vận đơn quét trong kỳ.
- **Vận đơn quét chưa có đơn**: đã quét trong kỳ, không có mã đơn và mã vận đơn cũng không xuất hiện trong file Shopee đã nhập.
- **Tồn chưa bàn giao quá N giờ**: vận đơn đang "Đã quét" mà quét cách đây > N giờ (mặc định 24); là trạng thái hiện tại, **không phụ thuộc kỳ**. Ví dụ quét cách 50 giờ: N=24 → có; N=72 → không.
- **Phiếu lệch**: phiếu đã xác nhận trong kỳ có chênh lệch ≠ 0; "kiện chênh lệch" = tổng |chênh lệch| (ví dụ −1 và +2 → 3), "ròng" = tổng đại số (+1).
- **Quét trùng**: gom theo mã, đếm số lần, lần đầu/lần cuối.

### 3.7 Báo cáo
Tính theo ngày Việt Nam (UTC+7). Lượt quét chia 3 nhóm: Đã quét (`ok`+`ok_new`), Trùng, Từ chối (rejected+not_found). Trung bình quét→bàn giao = trung bình (giờ bàn giao − giờ quét) của các kiện bàn giao trong kỳ (kiện quét 08:00, bàn giao 13:00 → 5 giờ; thêm một kiện 3 giờ → trung bình 4 giờ). "ĐVVC chậm nhất" xếp theo kiện tồn lâu nhất (hiện tại), kèm số kiện tồn và tồn trung bình.

### 3.8 Nhập file
Cột: **Mã vận đơn** (bắt buộc), Mã đơn hàng, Đơn vị vận chuyển, Ngày (YYYY-MM-DD hoặc DD/MM/YYYY); chấp nhận thêm vài tên cột đồng nghĩa (Tracking, DVVC, Order ID…). Tiêu đề nằm trong 30 dòng đầu; tối đa 20.000 dòng, 40 MiB.
- Dòng lỗi (không nhập): mã trống / quá dài, ngày sai ("Ngày không hợp lệ: … (dùng YYYY-MM-DD hoặc DD/MM/YYYY)."). Mã lặp trong file: bỏ qua dòng sau ("Trùng mã trong file (đã xử lý ở dòng X)").
- Mã đã có: cập nhật liên kết đơn / DVVC (chỉ khi chưa nằm trong phiếu) / ngày; **không bao giờ đổi trạng thái** (đã quét/đã bàn giao giữ nguyên); vận đơn đã hủy → bỏ qua; không đổi gì → "Không có thay đổi."
- Mã đơn trùng số đơn bán lẻ/sỉ/nội bộ trong ERP thì tự gán kênh và id đơn; mã khác lưu nguyên văn (kênh chưa rõ). DVVC ghi trên file không có trong Master Data → chỉ lưu tên và có cảnh báo; DVVC trống → đoán theo tiền tố.
- Ví dụ (test): file 6 dòng gồm 2 dòng hợp lệ, 1 mã trùng, 1 mã trống, 1 ngày sai, 1 mã 100 ký tự → tạo 2, bỏ qua 1, lỗi 3 (dòng 3, 6, 7); xem trước không ghi gì.
- Lỗi file: 422 "Chỉ hỗ trợ file .xlsx hoặc .csv.", "Không tìm thấy cột 'Mã vận đơn' trong file.", "File có tiêu đề nhưng không có dòng dữ liệu."

### 3.9 Tác vụ hủy hàng loạt
Đối tượng: nguồn "nhập từ file", trạng thái Đã tạo, chưa quét, không nằm trong phiếu, ngày (cột Ngày trong file, nếu trống thì ngày nhập) **cũ hơn N ngày** (N từ 1 đến 365). Phải xem trước rồi xác nhận kèm đúng số lượng đã xem; nếu số thay đổi → 409 "Số vận đơn thay đổi so với bản xem trước (A → B). Hãy xem trước lại." Chỉ chuyển sang Đã hủy, ghi chú "Tự hủy: nhập từ file, chưa quét sau N ngày."

### 3.10 Nhân viên, ca, lịch
Mã nhân viên chuẩn hóa HOA, duy nhất; một tài khoản chỉ gắn một nhân viên ("Tài khoản này đã gắn với nhân viên khác."). Giờ ca dạng HH:MM, bắt đầu ≠ kết thúc ("Giờ bắt đầu và kết thúc ca không được trùng nhau."). Không xóa nhân viên/ca đã có lịch hoặc lịch sử quét → 409 gợi ý chuyển "Ngừng". Phân ca trùng (cùng nhân viên, ngày, ca) → "Nhân viên đã được phân vào ca này trong ngày đó."; nhân viên/ca "Ngừng" không phân được. Lịch xem tối đa 63 ngày.

## 4. Dữ liệu (bảng mới, mỗi bảng có `workspace_id`)

| Bảng | Trường chính | Ràng buộc duy nhất | Bất biến |
|---|---|---|---|
| `wms_shipments` (Vận đơn) | tracking_code, carrier_id/carrier_name, order_channel/order_ref/order_number, warehouse_id, status, source (manual/import/scan), unmatched, ship_date, scanned_at/by/staff/shift, handover_id, handed_over_at, note, version | (workspace, tracking_code) | Không xóa nếu đã từng quét; đã hủy không sửa; đã bàn giao không hủy |
| `wms_scan_logs` (Nhật ký quét) | code, result, shipment_id, user, staff, shift, warehouse, message, at | — | Chỉ thêm, không có API sửa/xóa |
| `wms_handovers` (Phiếu bàn giao) | number, carrier, warehouse, status, expected_count, carrier_count, discrepancy, note, confirm_note, confirmed_by/at, version | (workspace, number) | Đã xác nhận/hủy không sửa; không có API xóa phiếu |
| `wms_staff` | code, name, phone, user_id, status, version | (workspace, code) | Không xóa nếu đã có lịch/lịch sử quét |
| `wms_shifts` | name, start_time, end_time, status, version | (workspace, name) | như trên |
| `wms_shift_assignments` | date, staff_id, shift_id, warehouse_id | (workspace, date, staff, shift) | xóa được (bỏ phân ca) |

Ngoài ra: ghi nhật ký kiểm toán (`AuditLog`) cho thao tác ghi (không ghi cho từng lượt quét — đã có `wms_scan_logs`); `Partner.extra["tracking_prefixes"]` của Master Data được ghi khi cấu hình tiền tố. Thời điểm lưu theo UTC, hiển thị theo giờ trình duyệt.

## 5. API (`/api/wms`)

Vai trò: **R** = owner, admin, manager, accountant, warehouse; **W** = owner, admin, manager, warehouse; **M** = owner, admin, manager.

| Method | Path | Vai trò | Mô tả |
|---|---|---|---|
| GET | /warehouses, /carriers | R | Danh sách chọn |
| PUT | /carriers/{id}/prefixes | M | Đặt tiền tố mã |
| POST | /scan | W | Quét xuất kho |
| GET | /scan/context, /scan/recent | R | Ngữ cảnh người quét, 20 lượt gần nhất |
| GET | /shipments | R | Danh sách (lọc, phân trang) |
| POST | /shipments | W | Tạo tay |
| POST | /shipments/import | W | Nhập file (`dry_run=true` mặc định = xem trước) |
| GET | /shipments/{id} | R | Chi tiết + lịch sử quét |
| PUT | /shipments/{id} | W | Sửa ghi chú/DVVC/liên kết đơn (cần version) |
| POST | /shipments/{id}/cancel | W | Hủy (cần version) |
| DELETE | /shipments/{id} | W | Xóa vận đơn chưa từng quét |
| GET | /import/template | R | Tiêu đề + dòng mẫu |
| GET | /handovers, /handovers/{id} | R | Danh sách, chi tiết kèm kiện |
| POST | /handovers | W | Tạo phiếu |
| PUT | /handovers/{id} | W | Sửa ghi chú/kho khi còn mở |
| POST | /handovers/{id}/scan | W | Thêm kiện bằng mã |
| DELETE | /handovers/{id}/shipments/{sid} | W | Gỡ kiện khi còn mở |
| POST | /handovers/{id}/confirm | W | Xác nhận (version, carrier_count, note) |
| POST | /handovers/{id}/cancel | W | Hủy phiếu mở |
| GET | /reconcile | R | Đối soát (date_from, date_to, stale_hours, channels) |
| GET | /stats | R | Báo cáo |
| GET/POST | /staff; PUT/DELETE /staff/{id} | GET: R; ghi: M | Nhân viên |
| GET | /members | M | Tài khoản workspace để gắn nhân viên |
| GET/POST | /shifts; PUT/DELETE /shifts/{id} | GET: R; ghi: M | Ca |
| GET | /schedule | R | Lịch ca (tối đa 63 ngày) |
| POST / DELETE | /schedule, /schedule/{id} | M | Phân / bỏ ca |
| POST | /tasks/cancel-stale-imports | M | Xem trước / xác nhận hủy hàng loạt |

Mã lỗi: 401 chưa đăng nhập, 403 sai quyền hoặc không thuộc workspace, 404 không thấy (kể cả dữ liệu workspace khác), 409 xung đột version/trạng thái, 422 dữ liệu sai (`{message, errors[]}`).

## 6. Phân quyền theo vai trò

| Vai trò | Xem | Quét, vận đơn, bàn giao, nhập file | Nhân viên/ca/lịch, tiền tố, tác vụ hủy hàng loạt |
|---|---|---|---|
| owner, admin, manager | Có | Có | Có |
| warehouse (nhân viên kho) | Có | Có | Không (xem được, API trả 403 khi ghi) |
| accountant (kế toán) | Có | Không (403) | Không |
| viewer | **Không** (mọi API wms trả 403; việc ẩn menu trên giao diện **[chưa kiểm chứng]**) | Không | Không |

Quyền được máy chủ kiểm tra lại ở mỗi lần gọi (test `test_role_matrix`).

## 7. Liên kết với phân hệ khác

- **Đọc**: Master Data (Đối tác loại DVVC, Kho); Đơn hàng (`services/orders.collect`: TikTok/Shopee từ file đã nhập, bán lẻ, đơn sỉ, nội bộ); dữ liệu Shopee Order.all đã nhập (cột "Mã vận đơn").
- **Ghi**: chỉ bảng `wms_*`, nhật ký kiểm toán và `Partner.extra.tracking_prefixes`. **Không** ghi tồn kho, không đổi đơn hàng, chưa cấp dữ liệu cho phân hệ Hàng hoàn **[chưa kiểm chứng việc Hàng hoàn có đọc bảng WMS không]**.
- **BI** (`services/wms_kpis.py`, tự được `kpi_registry` gom; có test không báo lỗi). % là số 0–100 (1 chữ số thập phân):

| Mã | Tên | Đơn vị | Tốt khi |
|---|---|---|---|
| wms.scanned | Vận đơn quét xuất kho | số | tăng |
| wms.handover_rate | Tỷ lệ đã bàn giao (trên số đã quét) | % | tăng |
| wms.backlog | Tồn chưa bàn giao > 24h | số | giảm |
| wms.duplicate_rate | Tỷ lệ quét trùng | % | giảm |
| wms.unshipped_orders | Đơn chưa có vận đơn quét xuất kho | số | giảm |
| wms.discrepancy_parcels | Kiện chênh lệch khi bàn giao | số | giảm |

| Cảnh báo | Điều kiện | Mức |
|---|---|---|
| wms.backlog | có kiện đã quét chưa bàn giao > 24 giờ | warning; **danger** nếu kiện lâu nhất > 72 giờ |
| wms.discrepancy | có phiếu lệch trong kỳ | warning |
| wms.unshipped | có đơn quá 48 giờ chưa có vận đơn quét | warning; **danger** nếu ≥ 20 đơn |

Dữ liệu trống không gây lỗi (có test).

## 8. Kiểm thử

Chạy trên PostgreSQL thật: **73 ca kiểm thử WMS đều đạt** (toàn bộ bộ test dự án 384 đạt khi chạy lần cuối).
- `test_wms_engine.py` — 24 ca (18 hàm), không cần DB: chuẩn hóa mã, đoán DVVC (tiền tố dài nhất, mơ hồ), quyết định quét, chọn ca (ca qua đêm, kho), quy tắc hủy/xóa, khác DVVC, quy tắc thêm kiện vào phiếu, tính chênh lệch/ghi chú, số phiếu, tỷ lệ/giờ, ranh giới ngày VN, khớp đơn–vận đơn (số đơn, cột vận đơn Shopee, sắp xếp cũ nhất).
- `test_wms.py` — 38 ca: quét (mã mới, trùng, đã hủy, not_found, mã rỗng, đoán DVVC, gán nhân viên/ca, gắn mã đơn + cảnh báo lệch, kho ngoài workspace, quét đồng thời, nhật ký), vận đơn (tạo/trùng, sửa + version, hủy/xóa, lọc & phân trang, chi tiết), nhập file (xem trước không ghi, ghi, không hạ trạng thái, nhập lại không đổi, gán đơn ERP, CSV, file hỏng), phiếu bàn giao (luồng đủ có lệch, từ chối các trường hợp, gỡ/hủy, version cũ, bất biến), nhân viên/ca/lịch, tiền tố, tác vụ hủy hàng loạt, ma trận vai trò, **cô lập workspace**.
- `test_wms_reports.py` — 11 ca với số tính tay: đối soát (đơn–vận đơn, lọc kênh, workspace khác không ảnh hưởng, tồn theo ngưỡng giờ, phiếu lệch, quét trùng), thống kê (theo ngày/nhân viên/ca/kho/DVVC, giờ quét→bàn giao, ĐVVC chậm), KPI/cảnh báo, tích hợp registry BI.
- **Không có test giao diện tự động.** Giao diện đã `tsc` sạch và duyệt tay trên trình duyệt với dữ liệu seed (xem các màn hình, mở ngăn chi tiết, quét thử, mở hộp thoại xác nhận bàn giao, kiểm tra không tràn ngang ở 375px).

## 9. Giả định & quyết định cần chủ sản phẩm duyệt

1. Mỗi lượt quét trả HTTP 200 kể cả bị từ chối; lỗi chỉ khi mã rỗng/quá dài.
2. Đơn **bán lẻ** (kể cả bán tại cửa hàng) vẫn tính là "cần xuất kho"; đơn cũ trước khi dùng WMS cũng sẽ hiện "chưa xuất kho" — cần gắn vận đơn hoặc chọn kỳ phù hợp.
3. Khớp đơn theo mã đơn/số đơn **gõ hoặc nhập vào vận đơn**; marketplace chỉ tự khớp nếu file Shopee có cột "Mã vận đơn". TikTok chưa có cách khớp tự động.
4. Bắt buộc ghi chú khi số kiện DVVC nhận khác số đã quét; hệ thống không biết kiện nào thiếu. Kiện vẫn chuyển "Đã bàn giao" dù lệch.
5. Phiếu bàn giao bắt buộc chọn DVVC từ Master Data; kiện khác DVVC hoặc khác kho (khi cả hai có kho) bị từ chối.
6. Ngưỡng cố định: tồn > 24 giờ (đổi được trên màn Đối soát nhưng KPI/cảnh báo BI dùng 24), đơn quá 48 giờ, cảnh báo đỏ khi tồn > 72 giờ hoặc ≥ 20 đơn.
7. "Ngày" trong thống kê là giờ Việt Nam; bộ đếm "hôm nay" và bộ lọc ngày ở trình duyệt dùng giờ của máy người dùng cho phần lịch ca/"tuần này" — máy đặt múi giờ khác Việt Nam có thể lệch.
8. Quyền cấu hình tiền tố DVVC cấp cho manager+ dù dữ liệu thuộc Master Data (chỉ ghi khóa `tracking_prefixes`).
9. Phần trăm gửi cho BI là 0–100, không phải 0–1.
10. Không hoàn tác lượt quét; sửa nhầm bằng cách hủy vận đơn.
11. Tỷ lệ "chưa gắn đơn" ở Báo cáo (chỉ dựa vào mã đơn đã gắn) có thể cao hơn "vận đơn quét chưa có đơn" ở Đối soát (có tra thêm file Shopee).

## 10. Giới hạn, chưa làm, chưa kiểm chứng

- Chưa làm: API DVVC/sàn, in tem, tồn kho, chỉ ra kiện lệch, sửa phiếu đã xác nhận, xóa phiếu, lọc ngày trên danh sách phiếu (API có, giao diện chưa), chia nhỏ khi file > 20.000 dòng.
- Chưa kiểm chứng: bản in phiếu (`window.print`); âm báo; súng quét thật (USB/Bluetooth); bước chọn file trong trình hướng dẫn nhập (API đã test, bấm thật trên trình duyệt chưa chạy); tồn > 24 giờ và đơn > 48 giờ trên dữ liệu seed (cần chờ thời gian — các tình huống này chỉ được test tự động bằng cách lùi giờ trong DB); thao tác vai trò kế toán/nhân viên kho trên giao diện (chỉ test qua API).
- Báo cáo kéo dài tối đa 400 ngày; mỗi bảng đối soát tối đa 500 mục.
- Lỗi/điểm chưa đúng phát hiện khi viết tài liệu (chưa sửa theo yêu cầu "không đổi mã"):
  1. **Ngăn chi tiết vận đơn**: nút Lưu luôn gửi cả DVVC, nên với vận đơn đã nằm trong phiếu hoặc đã bàn giao, sửa chỉ ghi chú cũng bị 409 "không đổi được đơn vị vận chuyển" (trong khi giao diện nói vẫn sửa được ghi chú). Vận đơn chỉ có tên DVVC (không có id) bị xóa tên khi lưu.
  2. Cùng ngăn đó ghi đè **cả** `order_ref` và `order_number` bằng một giá trị: với đơn ERP (ref = id nội bộ, số = SI-…) lưu ghi chú sẽ làm mất id (khớp theo số đơn vẫn hoạt động).
  3. Thông báo của kết quả `ok_new` luôn nói "chưa gắn đơn hàng" kể cả khi người quét đã nhập mã đơn.

## 11. Kịch bản test thủ công (dữ liệu demo)

**Chuẩn bị.** Chạy backend (:8000) và frontend (http://localhost:5173). Nạp dữ liệu demo (một lần, chạy lại không nhân đôi):
`cd backend && uv run python scripts/seed_wms.py` (đăng nhập `demo@example.com` / `demo-pass-123`; script tự tạo tài khoản nếu chưa có).
Dữ liệu tạo ra: kho **Kho Hà Nội**; DVVC **SPX Express** (tiền tố SPX), **Giao Hàng Nhanh** (GHN), **Viettel Post** (VTP, VT), **J&T Express** (8, JT); nhân viên NV01 *Nguyễn Văn An* (gắn tài khoản demo), NV02, NV03; ca **Ca sáng 07:00–15:00**, **Ca chiều 15:00–23:00**, lịch T2–T7 tuần này; 6 đơn sỉ đã xác nhận (khách KH-WMS1, MIU88); 24 vận đơn `*-DEMO-0001…0024` (SPX khi số chia hết cho 4 hoặc dư 3, GHN dư 1, VTP dư 2), trong đó 18 vận đơn đầu đã quét, 1 lượt quét trùng, 1 vận đơn lạ `GHN-DEMO-LẠ-9999`; 3 phiếu: BG-…-001 (SPX, đã quét 8, DVVC nhận 7, **lệch −1**), BG-…-002 (GHN, 2/2), BG-…-003 (Viettel Post, **đang mở**, 1 kiện `VTP-DEMO-0002`). Vận đơn 0019–0024 còn "Đã tạo". Thanh kỳ ở trên phải bao gồm hôm nay (mặc định: tháng này). Giá trị mong đợi dưới đây là của dữ liệu vừa nạp, chưa thao tác thêm.

| # | Bước (nhấp / nhập) | Kết quả mong đợi |
|---|---|---|
| 1 | Đăng nhập; chọn menu **Kho vận / WMS** | Mở "Quét vận đơn"; dòng phụ "Nhân viên: Nguyễn Văn An · Ca: Ca sáng/Ca chiều (…)" nếu hôm nay có phân ca (CN không có ca → "Hôm nay chưa được phân ca"). Bộ đếm hôm nay: Đã quét 19, Quét trùng 1 |
| 2 | Chọn kho "Kho Hà Nội". Ô quét gõ `spx-demo-0019` + Enter | Biểu ngữ **xanh** "ĐÃ QUÉT XUẤT KHO", mã `SPX-DEMO-0019`, SPX Express · Đơn 260000019 · Kho Hà Nội. Ô trống, con trỏ vẫn ở ô quét. Đã quét → 20 |
| 3 | Quét lại `SPX-DEMO-0019` | Biểu ngữ **vàng** "QUÉT TRÙNG", "Lần đầu: giờ · Nguyễn Văn An · ca". Quét trùng → 2; trạng thái không đổi |
| 4 | Quét `GHN-DEMO-0001` | **Vàng** "QUÉT TRÙNG", thông báo có "đã bàn giao (BG-…-002)" |
| 5 | Quét mã mới `ABC123` | **Vàng** "ĐÃ TẠO MỚI · CHƯA GẮN ĐƠN"; trong bảng 20 lượt xuất hiện "Quét mới", cột đơn hàng "Chưa gắn đơn" |
| 6 | Bỏ chọn "Tạo mới nếu chưa có vận đơn", quét `KHONGCO1` | **Đỏ** "KHÔNG TÌM THẤY"; không tạo vận đơn. Bật lại tùy chọn |
| 7 | Bật "Quét kèm mã đơn hàng": ô 1 gõ `260000099` Enter, ô 2 gõ `XYZ789` Enter | Con trỏ nhảy sang ô 2; kết quả vàng "ĐÃ TẠO MỚI…" nhưng vận đơn có đơn `260000099` (lưu ý: dòng chữ biểu ngữ vẫn nói "chưa gắn đơn" — lỗi nhỏ mục 10.3). Tắt chế độ này |
| 8 | Vào **Danh sách vận đơn**. Ô tìm gõ `DEMO-0024` | 1 dòng, trạng thái "Đã tạo". Bấm dòng → ngăn chi tiết |
| 9 | Trong ngăn chi tiết bấm **Hủy vận đơn** → nhập lý do "test" → **Xác nhận hủy** | Trạng thái "Đã hủy"; ghi chú có "Hủy: test"; nút Hủy/Xóa biến mất |
| 10 | Về **Quét vận đơn**, quét `SPX-DEMO-0024` | **Đỏ** "BỊ TỪ CHỐI" — "Vận đơn đã bị hủy: không được xuất kho." |
| 11 | Danh sách vận đơn → **Thêm vận đơn**: mã ` t-001 `, ghi chú "thử" → Lưu | Vận đơn `T-001` (không còn khoảng trắng, HOA), "Đã tạo". Thêm lại `t-001` → lỗi "Mã vận đơn T-001 đã tồn tại." |
| 12 | Mở `T-001` → **Xóa** → xác nhận | Biến mất. Thử mở `SPX-DEMO-0003` (đã bàn giao): **không có** nút Xóa và Hủy; chỉ có nút Sửa ghi chú / liên kết đơn |
| 13 | Lọc: bấm chip "Đã quét xuất kho"; tích "Chỉ vận đơn chưa gắn đơn"; **Xuất CSV** | Danh sách thu hẹp theo bộ lọc; tải file `van-don_<ngày>.csv` mở bằng Excel đọc đúng tiếng Việt |
| 14 | **Đối soát xuất kho** | Đơn cần xuất kho 6; đã quét 5/6 = 83,3%; 1 đơn chưa có vận đơn quét (đơn sỉ `SI-…-002`, tuổi vài giờ đến ~1,5 ngày); kiện chênh lệch 1 (1 phiếu, ròng −1); tỷ lệ trùng khoảng 5–10% tùy số lần bạn đã quét trùng. Bảng "Vận đơn quét chưa có đơn" liệt kê `GHN-DEMO-LẠ-9999`, `ABC123`… |
| 15 | Ở dòng đơn chưa xuất kho bấm **Tạo vận đơn** | Mở Danh sách vận đơn với form "Thêm vận đơn" đã điền sẵn số đơn. Nhập mã `TEST-ORD-1` → Lưu |
| 16 | Quét `TEST-ORD-1` ở màn Quét, rồi mở lại Đối soát | Đơn chưa xuất kho = 0, tỷ lệ đã quét 6/6 = 100% |
| 17 | Đối soát: đổi "quá [24] giờ" thành 1 | Bảng "Đã quét nhưng chưa bàn giao quá 1 giờ" liệt kê các kiện quét hơn 1 giờ trước mà chưa bàn giao (ví dụ GHN-DEMO-0009, VTP-DEMO-0010); với ngưỡng 24 giờ bảng trống ngay sau khi nạp seed **[tồn thật > 24 giờ cần chờ]** |
| 18 | **Bàn giao vận chuyển** → bấm phiếu `BG-…-003` (Đang mở) | Màn làm việc: 1 kiện `VTP-DEMO-0002` |
| 19 | Quét vào phiếu: `VTP-DEMO-0006` | Xanh "ĐÃ THÊM VÀO PHIẾU"; số kiện = 2 |
| 20 | Quét `VTP-DEMO-0006` lần nữa | Vàng "ĐÃ CÓ TRONG PHIẾU" |
| 21 | Quét `SPX-DEMO-0019` | Đỏ "KHÔNG THÊM ĐƯỢC": "Vận đơn thuộc đơn vị vận chuyển khác (SPX Express)…" |
| 22 | Quét `SPX-DEMO-0001`… đã bàn giao: thử `SPX-DEMO-0003` | Đỏ: "Vận đơn đã bàn giao (BG-…-001)." |
| 23 | Quét `VTP-DEMO-0022` (còn "Đã tạo") | Đỏ: "Vận đơn chưa được quét xuất kho." |
| 24 | Quét `KHONGCO2` | Đỏ "KHÔNG TÌM THẤY" |
| 25 | Bấm thùng rác cạnh `VTP-DEMO-0006` | Kiện bị gỡ, số kiện = 1; kiện vẫn "Đã quét xuất kho" (kiểm ở Danh sách) |
| 26 | Quét lại `VTP-DEMO-0006`, bấm **Xác nhận bàn giao**, ô "thực nhận" gõ `3` | Dòng đỏ "Chênh lệch +1 kiện (vận chuyển nhận dư). Bắt buộc ghi chú lý do."; nút xác nhận bị khóa |
| 27 | Sửa thành `2` | Dòng xanh "Khớp số kiện."; nút mở. Bấm **Xác nhận bàn giao** |
| 28 | Quan sát phiếu | Trạng thái "Đã xác nhận", Đã quét 2 · Thực nhận 2 · Chênh lệch 0; không còn ô quét, nút Hủy/Xác nhận; ghi "Phiếu đã xác nhận và không thể chỉnh sửa". Kiện chuyển "Đã bàn giao" |
| 29 | Tạo phiếu mới: **Tạo phiếu bàn giao**, DVVC "SPX Express", kho "Kho Hà Nội" | Tạo số `BG-<hôm nay>-004`. Thêm 0 kiện → nút Xác nhận bị khóa (phiếu chưa có kiện) |
| 30 | Quét vào phiếu `SPX-DEMO-0019` (đã quét ở bước 2); thấy biểu ngữ xanh và số kiện = 1; bấm **Hủy phiếu** → xác nhận | Phiếu "Đã hủy"; `SPX-DEMO-0019` về "Đã quét xuất kho", cột Phiếu BG trống |
| 31 | Mở phiếu `BG-…-001` rồi bấm **In phiếu** | Hộp thoại in chỉ có phiếu (tiêu đề, bảng kiện, 2 ô ký tên) **[chưa kiểm chứng]** |
| 32 | **Báo cáo & thống kê** | 6 ô chỉ số, biểu đồ theo ngày có cột hôm nay, theo nhân viên có "Nguyễn Văn An"; "TB từ quét đến bàn giao" là số giờ; **Xuất CSV** tải được |
| 33 | **Nhân viên & ca làm việc** → tab Lịch ca tuần: chọn "+ ca" cho NV02 vào Chủ nhật | Xuất hiện thẻ ca; bấm × xóa được. Thêm cùng ca hai lần: ô chọn không còn ca đó (tránh trùng) |
| 34 | Tab Nhân viên → Thêm nhân viên mã `nv04`, tên "Phạm D" | Mã thành `NV04`. Thêm lại `NV04` → "Mã nhân viên đã tồn tại." Xóa `NV01` → "Nhân viên đã có lịch ca hoặc lịch sử quét…" (không xóa được) |
| 35 | Tab Ca làm việc → Thêm ca "Ca đêm" 22:00–06:00 | Hiện "(qua đêm)". Thêm ca có giờ bắt đầu = kết thúc → "Giờ bắt đầu và kết thúc ca không được trùng nhau." |
| 36 | **Nhập dữ liệu**: Tải file mẫu, mở bằng Excel, thêm dòng `IMP-001, 260000050, SPX Express, 2026-01-05`, một dòng mã trống, một dòng `IMP-002` ngày `abc`, lưu .csv/.xlsx. Chọn file → **Xem trước** | Tạo mới 1 (+ dòng mẫu nếu còn), lỗi 2 (mã trống; ngày không hợp lệ); chưa có gì được ghi (kiểm Danh sách: chưa có `IMP-001`) |
| 37 | Bấm **Xác nhận nhập** | "Đã nhập xong…"; Danh sách có `IMP-001` "Đã tạo"; nhập lại cùng file → tạo 0, bỏ qua tất cả |
| 38 | Phần "Hủy vận đơn nhập từ file chưa quét quá N ngày": N = 30 → **Xem trước số lượng** | Báo có ít nhất 1 vận đơn (`IMP-001`, ngày 2026-01-05 → cũ); chưa hủy gì |
| 39 | Bấm "Hủy N vận đơn…" → xác nhận | "Đã hủy N vận đơn."; `IMP-001` → "Đã hủy". Vận đơn đã quét/tạo tay/seed không bị đụng |
| 40 | Phần tiền tố: đặt Viettel Post thành `VTP, VT, VPOST` → Lưu; quét `VPOST123` | Quét tạo mới với DVVC "Viettel Post" (tự nhận theo tiền tố) |
| 41 | **Phân quyền** — tạo tài khoản kế toán và nhân viên kho (đăng ký tài khoản, rồi Owner thêm vào workspace ở Master Data > Tài khoản với vai trò accountant / warehouse) **[bước giao diện cấp quyền chưa kiểm chứng; API đã test]**. Đăng nhập kế toán vào WMS | Xem được mọi trang, thấy "Bạn chỉ có quyền xem"; không thấy ô quét/nút ghi |
| 42 | Đăng nhập nhân viên kho | Quét được, tạo phiếu, nhập file được; tab Nhân viên & ca không có nút thêm/sửa; phần tiền tố/tác vụ hủy hàng loạt không sửa được |
| 43 | Đăng nhập vai trò viewer | Không có dữ liệu WMS (API trả 403); menu Kho vận có thể bị ẩn **[chưa kiểm chứng]** |
| 44 | **Xung đột phiên bản**: mở cùng một vận đơn ở hai tab; tab A đổi ghi chú và lưu; tab B đổi ghi chú khác và lưu | Tab B báo "Vận đơn đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu." (danh sách được làm mới) |
| 45 | **Lỗi đã biết (xác nhận 10.1)**: mở `GHN-DEMO-0001` (đã bàn giao) → Sửa ghi chú → Lưu | Hiện lỗi 409 về đơn vị vận chuyển dù chỉ sửa ghi chú — đây là lỗi giao diện đã ghi ở mục 10 |
