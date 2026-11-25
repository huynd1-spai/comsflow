# Phân hệ Marketing / KOC Hub

Tài liệu cho chủ sản phẩm kiểm thử tay. Mọi nội dung dưới đây được đối chiếu với code (`backend/app/{models_marketing,engines/marketing*,services/marketing*,routers/marketing}.py`, `frontend/src/pages/marketing/*`) và test (`backend/tests/test_marketing*.py`). Mục nào chưa kiểm chứng được ghi rõ **[CHƯA KIỂM CHỨNG]**.

---

## 1. Mục tiêu & phạm vi

Marketing/KOC là bước đầu của chuỗi: KOC bán hàng (affiliate) tạo đơn, đồng thời tạo chi phí chảy sang Tài chính. Phân hệ này quản lý booking KOC, nội dung, thanh toán, ngân sách và hiệu quả. KOC và Agency **không** tạo mới trong phân hệ này: dùng lại đối tác loại `koc` / `agency` của Dữ liệu gốc.

| Mục mindmap | Đã làm | Màn hình |
|---|---|---|
| Danh sách KOC | Danh sách đối tác loại KOC kèm hiệu quả (booking, GMV, ROI, công nợ); tạo/sửa KOC bằng form Dữ liệu gốc | KOC & tài khoản TikTok |
| Tài khoản TikTok | Nhiều handle/KOC, theo dõi, ngành hàng, trạng thái, lần cập nhật dữ liệu gần nhất | KOC & tài khoản TikTok |
| Agency | Danh sách agency, booking, phí, công nợ, ROI | Agency |
| Booking & chiến dịch | Chiến dịch (ngân sách, trạng thái), booking (cam kết video/LIVE/follow-up, phí cố định, hoa hồng %), máy trạng thái | Booking & chiến dịch |
| Đơn hàng mẫu | Tạo đơn nội bộ từ booking hoặc gắn đơn nội bộ có sẵn | Đơn hàng mẫu |
| Video / LIVE / Follow-up | Nhập tay, sửa, xác minh, xóa nội dung | Video / LIVE / Follow-up |
| TikTok Data Center | Nhập file XLSX/CSV: xem trước, ghi, lịch sử | TikTok Data Center |
| Đối soát tài khoản | Đối soát công nợ theo booking/KOC, quá hạn, trả thừa, xuất CSV, ghi nhận/hoàn lại thanh toán | Đối soát & thanh toán |
| Ngân sách & chi phí | Ngân sách so với cam kết so với đã chi, theo chiến dịch / tháng / agency / KOC; số "Chi phí Marketing" | Ngân sách & chi phí |
| Báo cáo hiệu quả | KPI, xếp hạng KOC (ROI, GMV, thấp nhất), chiến dịch, agency, biểu đồ xu hướng | Tổng quan & hiệu quả |

**Không làm:** kết nối API TikTok (dữ liệu chỉ từ file/nhập tay); ghi chi phí vào Tài chính (chỉ gợi ý nhập tay ở Tài chính > Chi phí, danh mục Marketing); tự tạo booking từ file; thanh toán/chuyển tiền thật; hợp đồng KOC, duyệt nội dung, nhắc việc/thông báo; chia sẻ doanh thu affiliate từ đơn TikTok thật (GMV chỉ lấy từ nội dung đã nhập).

---

## 2. Màn hình & chức năng

Thanh kỳ ở trên cùng chỉ ảnh hưởng **Tổng quan**, **Ngân sách** và bộ lọc tuỳ chọn ở **Video/LIVE**. Các trang còn lại tính toàn thời gian. Người chỉ có quyền xem thấy ghi chú "Bạn chỉ có quyền xem." và không có nút ghi.

### 2.1 Tổng quan & hiệu quả (`/marketing`)
- 8 thẻ số: chiến dịch đang chạy; chi phí đã chi trong kỳ; GMV từ KOC (kèm số đơn); ROI (kèm CPO); công nợ còn phải trả; khoản quá hạn; booking giao đúng hạn; số nội dung được tính (từ file / nhập tay).
- Biểu đồ đường GMV và chi phí (theo ngày nếu kỳ ≤ 62 ngày, ngược lại theo tháng); 3 bảng xếp hạng KOC (ROI cao, ROI thấp có chi phí, GMV cao) + biểu đồ cột; bảng theo chiến dịch và theo agency.
- Luôn hiện ghi chú "từ dữ liệu nhập / nhập tay", ROI = GMV / chi phí; chi phí theo ngày trả, GMV theo ngày đăng nên kỳ ngắn có thể lệch.

### 2.2 Danh sách KOC & tài khoản TikTok (`/marketing/kocs`)
- Tìm theo mã/tên/SĐT/handle; lọc trạng thái KOC. Mỗi dòng: tài khoản (handle, người theo dõi, ngành, ngày cập nhật dữ liệu), booking, GMV, ROI, phải trả, còn nợ.
- Nút **Thêm KOC** / bút chì sửa KOC (chỉ người có quyền Dữ liệu gốc): mở form đối tác Dữ liệu gốc (loại KOC).
- **+ Tài khoản**: handle (bỏ @, tự chuyển chữ thường), người theo dõi (nhập tay), ngành, trạng thái. Bút chì sửa; thùng rác xóa (có hộp xác nhận). Handle duy nhất toàn workspace.

### 2.3 Agency (`/marketing/agencies`)
- Danh sách agency với số KOC, booking, phí cố định, phải trả, đã trả, còn lại, GMV, ROI; bấm mũi tên để xem booking của agency và mở **Chi tiết** booking. Thêm/sửa agency qua form Dữ liệu gốc.

### 2.4 Booking & chiến dịch (`/marketing/campaigns`)
- Bảng chiến dịch (lọc Tất cả/Nháp/Đang chạy/Đã đóng): ngân sách + thanh mức dùng + nhãn "Vượt ngân sách", cam kết, đã chi, GMV, ROI. Nút: **Tạo chiến dịch**, **Kích hoạt**, **Đóng**, sửa, xóa (chỉ chiến dịch Nháp chưa từng có booking).
- Chọn chiến dịch → bảng booking của nó + **Thêm booking** (Nháp). **Chi tiết** mở cửa sổ booking: công nợ (phí cố định, hoa hồng, thưởng, tổng phải trả, đã trả, còn lại), nút chuyển trạng thái (có hộp xác nhận mô tả hậu quả; Hủy có ô "lý do"), Sửa booking, Xóa nháp, và 3 khối: Nội dung, Thanh toán, Đơn mẫu.
- Form booking: chiến dịch, KOC (chọn → tự điền hoa hồng mặc định từ Dữ liệu gốc nếu có), tài khoản TikTok, agency, phí cố định, hoa hồng %, số video/LIVE/follow-up cam kết, ngày booking, hạn giao, ghi chú.

### 2.5 Đơn hàng mẫu (`/marketing/samples`)
- 4 thẻ: số đơn mẫu, tổng số lượng, giá vốn mẫu (tham khảo), số đơn thiếu giá vốn. Lọc theo chiến dịch. Bảng: số đơn, ngày, KOC, sản phẩm, SL, giá vốn, trạng thái đơn, **Gỡ**.
- **Tạo đơn mẫu**: chọn booking (Đã chốt/Đang thực hiện/Đã giao), ngày, kho, SĐT/địa chỉ (để trống = lấy của KOC), các dòng sản phẩm (mã, phân loại, SL, đơn giá mặc định 0). Kết quả: đơn nội bộ **Nháp** ở Đơn hàng, mục đích "Gửi mẫu KOC <mã KOC> - <mã chiến dịch>", giá vốn tự lấy theo bảng giá vốn.
- **Gắn đơn có sẵn**: chọn đơn nội bộ có mục đích chứa "KOC", chưa hủy, chưa gắn booking nào.

### 2.6 Video / LIVE / Follow-up (`/marketing/content`)
- 4 thẻ (đếm theo trạng thái, lượt xem, đơn, GMV của nội dung Đã đăng + Đã xác minh). Lọc: tìm ID/tiêu đề/URL, loại, trạng thái, chiến dịch, nguồn (nhập tay / từ file); tuỳ chọn "chỉ trong kỳ".
- **Thêm nội dung** (nhập tay): booking, loại, ID, URL, tiêu đề, ngày đăng, trạng thái (Dự kiến/Đã đăng), lượt xem/thích/bình luận/chia sẻ/đơn/GMV.
- Mỗi dòng: **Xác minh** (nội dung Đã đăng), **Bỏ xác minh** (Đã xác minh), sửa, xóa (không có với nội dung Đã xác minh). Cột "Tương tác" = (thích+bình luận+chia sẻ)/lượt xem.

### 2.6b TikTok Data Center (`/marketing/datacenter`) — chỉ vai trò có quyền ghi
1. Chọn file .xlsx/.csv (≤ 40 MiB) và (tuỳ chọn) chiến dịch → **Xem trước** (không ghi gì).
2. Xem: số tạo mới / cập nhật / không đổi / handle chưa biết / chưa có booking / dòng lỗi; cột nhận diện; cột bị bỏ qua; danh sách dòng (tối đa 200) với nhãn kết quả; handle chưa biết có ô tích "Tạo KOC và tài khoản @…".
3. **Nhập dữ liệu** → hộp xác nhận liệt kê hậu quả → kết quả (tạo/cập nhật/bỏ qua). Bên dưới là lịch sử nhập file.

### 2.7 Đối soát & thanh toán (`/marketing/payments`)
- Tab **Thanh toán**: thẻ (chờ trả, đã trả net, quá hạn); lọc KOC/trạng thái/loại/chỉ quá hạn; **Ghi nhận khoản thanh toán** (có ô "Đã trả rồi" + ngày trả). Mỗi dòng: **Đã trả** (bắt buộc ngày trả, không quá hôm nay), sửa, hủy (chỉ khoản chờ trả), **Hoàn lại** (khoản đã trả).
- Tab **Đối soát công nợ**: 5 thẻ tổng; lọc chiến dịch, "chỉ booking có chênh lệch/vấn đề"; bảng theo booking (phải trả, đã trả, chờ trả, chưa lên lịch, còn lại, quá hạn, nhãn vấn đề); tổng hợp theo KOC; **Xuất CSV** (`doi-soat-koc.csv`, có BOM để Excel đọc tiếng Việt).

### 2.8 Ngân sách & chi phí (`/marketing/budget`)
- Thẻ: chi phí đã chi trong kỳ, ngân sách chiến dịch đang mở, cam kết, số chiến dịch vượt. Khung đỏ cho từng cảnh báo vượt ngân sách.
- Khung "Chi phí Marketing để ghi nhận ở Tài chính": số đã chi (tách theo loại khoản) + hướng dẫn vào Tài chính > Chi phí, danh mục Marketing (chỉ Owner/Admin có link).
- Bảng ngân sách theo chiến dịch (kèm giá vốn mẫu), biểu đồ + bảng theo tháng, bảng theo agency và theo KOC.

---

## 3. Logic nghiệp vụ

### 3.1 Máy trạng thái (máy chủ ép buộc; chuyển sai => 409)

| Đối tượng | Chuyển hợp lệ |
|---|---|
| Chiến dịch | Nháp → Đang chạy, Đã đóng; Đang chạy → Đã đóng; Đã đóng: hết |
| Booking | Nháp → Đã chốt, Đã hủy; Đã chốt → Nháp, Đang thực hiện, Đã hủy; Đang thực hiện → Đã giao, Đã hủy; Đã giao → Đang thực hiện, Đã tất toán, Đã hủy; Đã tất toán / Đã hủy: hết |
| Nội dung | Dự kiến → Đã đăng; Đã đăng → Đã xác minh, Dự kiến; Đã xác minh → Đã đăng |
| Thanh toán | Chờ trả → Đã trả, Đã hủy; Đã trả: bất biến (chỉ đảo bằng khoản hoàn lại) |

Thông báo chung: `Không thể chuyển booking từ 'Nháp' sang 'Đã tất toán'.` (tương tự chiến dịch/nội dung); lệch phiên bản: `Booking đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.` (409, kèm bản hiện tại).

### 3.2 Điều kiện chuyển trạng thái booking (422, danh sách lỗi hiển thị trong hộp xác nhận)
- **Chốt**: chiến dịch phải Đang chạy (`Chiến dịch X đang ở trạng thái 'Nháp': chỉ chốt booking khi chiến dịch đang chạy.`); cam kết ≥ 1 nội dung (`Cần cam kết ít nhất 1 video / LIVE / follow-up trước khi chốt booking.`); có hạn giao (`Cần đặt hạn giao trước khi chốt booking.`).
- **Về Nháp**: chỉ khi chưa có nội dung/thanh toán (`Booking đã có nội dung hoặc thanh toán: không đưa về Nháp được.`).
- **Đã giao**: số nội dung Đã đăng/Đã xác minh theo từng loại ≥ số cam kết (`Mới có 1/2 Video đã đăng.`).
- **Tất toán**: còn lại = 0 (`Còn chênh lệch thanh toán 1.000.000 ₫ (phải trả − đã trả phải bằng 0).`); không còn khoản chờ trả (`Còn 1 khoản thanh toán chưa trả hoặc chưa hủy.`); không còn nội dung Dự kiến (`Còn 1 nội dung chưa đăng (Dự kiến): hãy cập nhật hoặc xóa.`). Nội dung chỉ Đã đăng (chưa xác minh) vẫn cho tất toán, nhưng hoa hồng của nội dung đó không được tính.
- **Hủy**: số đã chi net phải = 0 (`Booking đã chi net 400.000 ₫: hãy ghi nhận hoàn tiền (refund) về 0 trước khi hủy; không xóa lịch sử thanh toán.`). Khi hủy, mọi khoản chờ trả tự chuyển Đã hủy, lý do được lưu, bản ghi giữ nguyên. Booking đã hủy hiển thị phải trả = 0.
- **Đóng chiến dịch**: không còn booking ở Nháp/Đã chốt/Đang thực hiện/Đã giao (`Còn 2 booking chưa tất toán hoặc chưa hủy: hãy tất toán/hủy trước khi đóng chiến dịch.`).

### 3.3 Quy tắc sửa / xóa
- **Booking**: sửa đủ trường khi Nháp/Đã chốt; khi Đang thực hiện/Đã giao chỉ sửa ghi chú, hạn giao, cam kết (đổi phí/hoa hồng/KOC/agency/tài khoản/ngày booking => `Booking đang thực hiện: chỉ sửa được ghi chú, hạn giao và số lượng cam kết (phí, hoa hồng, KOC đã khóa).`); Đã tất toán/Đã hủy: không sửa. Xóa chỉ khi Nháp và chưa có nội dung/thanh toán/đơn mẫu.
- **Chiến dịch**: sửa khi Nháp/Đang chạy (đổi mã chỉ khi Nháp); xóa chỉ khi Nháp và chưa từng có booking.
- **Nội dung**: chỉ thêm/sửa/xóa khi booking Đã chốt/Đang thực hiện/Đã giao. Đã xác minh: không sửa/xóa (`Nội dung đã xác minh: hãy bỏ xác minh trước khi sửa số liệu (hoa hồng đang dựa trên số này).`). Xác minh cần có ngày đăng và ít nhất một số liệu > 0 (`Chỉ xác minh được nội dung có số liệu (lượt xem, đơn hàng hoặc GMV từ file/nhập tay).`). ID trùng cùng loại: `ID 123 đã tồn tại ở nội dung khác cùng loại.`
- **Thanh toán**: chỉ ghi khi booking Đã chốt/Đang thực hiện/Đã giao. Khoản chờ trả sửa/hủy được; Đã trả: `Chỉ sửa được khoản đang chờ trả. Khoản đã trả là bất biến: muốn hủy hãy ghi nhận khoản hoàn lại (refund).` Hoàn lại = tạo khoản `refund` đã trả, cùng số tiền, liên kết khoản gốc; chỉ 1 lần (`Khoản này đã được hoàn lại.`); không hoàn lại khoản refund; không hoàn lại booking đã tất toán/hủy.
- Ngày trả: bắt buộc (`Cần nhập ngày trả (paid_date) khi đánh dấu đã trả.`), không ở tương lai (`Ngày trả không được ở tương lai.`).

### 3.4 Công thức (số nguyên VND)
- **Hoa hồng phải trả** = làm tròn (tổng GMV nội dung **Đã xác minh** × hoa hồng % / 100), không âm. *Ví dụ*: GMV xác minh 12.345.678 ₫ × 7,5% = 925.925,85 → **925.926 ₫**; GMV Đã đăng chưa xác minh không tính.
- **Tổng phải trả** = phí cố định + hoa hồng + thưởng (thưởng = tổng khoản `bonus` chưa hủy, chờ trả hoặc đã trả). **Đã trả** = Σ đã trả (phí+hoa hồng+thưởng) − Σ đã trả loại hoàn lại. **Còn lại** = phải trả − đã trả (âm = trả thừa).
  *Ví dụ*: phí 2.000.000 + 10% × GMV xác minh 5.000.000 (=500.000) + thưởng 300.000 = **2.800.000**; đã trả phí 2.000.000 + hoa hồng 200.000 − hoàn 100.000 = 2.100.000; còn lại **700.000**.
- **Cam kết** chiến dịch = Σ phí cố định booking không hủy (gồm Nháp); **đã chi** = Σ còn đã trả (net). Cảnh báo vượt khi ngân sách > 0 và (cam kết > ngân sách hoặc đã chi > ngân sách). *Ví dụ*: ngân sách 8.000.000, cam kết 5.000.000 + 4.000.000 = 9.000.000 → "Vượt ngân sách".
- **Ngân sách theo tháng** = ngân sách chiến dịch chia theo số ngày rơi vào tháng (phần dư vào tháng cuối). *Ví dụ*: 3.100.000 ₫ từ 15/01 đến 14/02 (17 + 14 ngày) → tháng 1: 1.700.000, tháng 2: 1.400.000.
- **Hiệu quả** (chỉ nội dung Đã đăng + Đã xác minh): ROI = GMV / đã chi; CPO = đã chi / số đơn; Tương tác = (thích + bình luận + chia sẻ) / lượt xem; mẫu số = 0 → hiển thị "—". *Ví dụ*: chi 2.600.000, GMV 6.000.000, 20 đơn, 100.000 xem, 4.000 tương tác → ROI **2,31x**, CPO **130.000 ₫**, tương tác **4,00%**.
- **Giao đúng hạn** = booking Đã giao/Đã tất toán có hạn giao trong kỳ mà ngày giao ≤ hạn giao.

### 3.5 Nhập file Data Center
- Nhận diện cột theo tên (bỏ dấu, không phân biệt hoa thường), ví dụ: handle / Tài khoản / creator; ID video / video id / content id; URL / link; Ngày đăng / post date; Lượt xem / views; Thích; Bình luận; Chia sẻ; Đơn hàng / orders; GMV / Doanh thu / revenue; Loại / type. Dòng tiêu đề tìm trong 30 dòng đầu, cần cột tài khoản + ít nhất 1 cột khác, và **ID video hoặc URL** (ID có thể trích từ URL TikTok).
- Số chấp nhận `1.234`, `1,234`, `12,5K`, `1.2M`, `1.250.000 ₫`; số âm/chữ => dòng lỗi.
- Khoá cập nhật: (loại, ID). Dòng trùng trong file: lấy dòng cuối. Kết quả mỗi dòng: Tạo mới / Cập nhật / Không đổi / Đã xác minh (giữ nguyên) / Xung đột KOC / Handle chưa biết / Chưa có booking / Nhiều booking / Booking đã đóng / Lỗi.
- Gắn booking: booking Đã chốt/Đang thực hiện/Đã giao của KOC sở hữu handle; nếu nhiều → ưu tiên booking có chiến dịch chứa ngày đăng; còn nhiều → "Nhiều booking" (chọn chiến dịch rồi xem trước lại). **Không bao giờ tạo booking.**
- Handle chưa biết chỉ tạo KOC + tài khoản khi người dùng tích xác nhận; sau đó vẫn chưa có booking nên dòng không được nhập.
- Thông báo lỗi file: `Chỉ hỗ trợ file .xlsx hoặc .csv.`, `File vượt quá 40 MiB.`, `Không tìm thấy dòng tiêu đề: file cần có cột tài khoản (handle / Tài khoản) và ít nhất một cột số liệu hoặc ID video.`, `Thiếu cột ID video hoặc URL: không có khóa để cập nhật nội dung (không thể nhận diện video).`

### 3.6 Đơn mẫu
Tạo đơn: booking phải Đã chốt/Đang thực hiện/Đã giao (`Booking đang 'Nháp': chỉ gửi/gắn mẫu khi Đã chốt, Đang thực hiện hoặc Đã giao.`); phải có ≥ 1 dòng (quy tắc đơn nội bộ của Orders). Gắn đơn có sẵn: `Chỉ gắn được đơn nội bộ có mục đích chứa 'KOC' (VD: Gửi mẫu KOC ...).`; đơn hủy không gắn được; một đơn chỉ gắn một booking (`Đơn này đã được gắn với một booking.`).

---

## 4. Dữ liệu

| Bảng | Trường chính | Ràng buộc |
|---|---|---|
| `mkt_koc_accounts` | partner_id (→ Dữ liệu gốc, loại KOC), handle (chữ thường, không @), followers, category, status, last_synced_at, version | handle duy nhất trong workspace |
| `mkt_campaigns` | code, name, start/end, budget, status, goal, product_codes, version | code duy nhất trong workspace |
| `mkt_bookings` | campaign_id, koc_partner_id, account_id?, agency_partner_id?, status, deliverables {videos,lives,followups}, fixed_fee, commission_percent, booked_at, due_date, delivered_at, settled_at, cancel_reason, version | khoá ngoại RESTRICT (không xóa KOC/agency/chiến dịch đang dùng) |
| `mkt_content` | booking_id, type, external_id?, url, title, post_date, views/likes/comments/shares/orders/gmv, status, source (manual/import), verified_at/by, version | (workspace, loại, external_id) duy nhất khi có ID |
| `mkt_payments` | booking_id, amount, kind (fee/commission/bonus/refund), due_date, paid_date, method, status, reference, reverses_id, version | — |
| `mkt_sample_links` | booking_id, order_id (→ đơn bán `sales_orders`) | mỗi đơn gắn tối đa 1 booking; xóa đơn nháp ở Orders => mất liên kết, booking giữ nguyên |
| `mkt_import_runs` | filename, rows_total, created, updated, skipped, result | lịch sử nhập |

**Bất biến / không xóa lịch sử**: khoản đã trả; số liệu nội dung đã xác minh; booking Đã tất toán/Đã hủy; chiến dịch Đã đóng; handle đã gắn booking (không đổi, không xóa: `Tài khoản đang gắn với 2 booking. Hãy đặt trạng thái Ngừng dùng thay vì xóa.`). Mọi ghi đều có nhật ký audit (`marketing.*`). KOC/agency đang dùng không xóa được từ Dữ liệu gốc: `Đối tác đang dùng trong Marketing/KOC (2 booking, 1 tài khoản TikTok). Hãy chuyển sang Ngừng dùng thay vì xóa.` (nếu KOC còn đơn hàng thì thông báo của Orders hiện trước).

---

## 5. API (`/api/marketing`; Đ = vai trò đọc, G = vai trò ghi, xem mục 6)

| Method | Đường dẫn | Quyền |
|---|---|---|
| GET | /kocs, /accounts, /agencies | Đ |
| POST | /kocs/{partner}/accounts | G |
| PUT / DELETE | /accounts/{id} | G |
| GET | /campaigns, /campaigns/{id} | Đ |
| POST | /campaigns; /campaigns/{id}/status | G |
| PUT / DELETE | /campaigns/{id} | G |
| GET | /bookings, /bookings/{id} | Đ |
| POST | /bookings; /bookings/{id}/status | G |
| PUT / DELETE | /bookings/{id} | G |
| GET | /content | Đ |
| POST | /content; /content/{id}/status | G |
| PUT / DELETE | /content/{id} | G |
| GET | /payments, /reconcile, /reconcile/export (CSV) | Đ |
| POST | /payments; /payments/{id}/pay; /payments/{id}/cancel; /payments/{id}/reverse | G |
| PUT | /payments/{id} | G |
| GET | /samples, /samples/available-orders | Đ |
| POST | /bookings/{id}/samples/order; /bookings/{id}/samples/link | G |
| DELETE | /samples/{id} | G |
| POST | /import/preview; /import/commit (multipart) | G |
| GET | /import/history | Đ |
| GET | /reports/overview; /reports/performance?group=koc\|campaign\|agency; /budget | Đ |

Chung: header `Authorization` + `X-Workspace-Id`; kỳ tối đa 400 ngày (422 nếu vượt); lỗi kiểm tra dữ liệu trả `{message, errors[]}`; lệch version trả 409 kèm `current`. Danh sách có giới hạn: chiến dịch 500, booking 2000, thanh toán 1500, nội dung tối đa 1000, KOC 1000.

---

## 6. Phân quyền theo vai trò

| Vai trò | Xem Marketing | Ghi (tạo/sửa/xác minh/thanh toán/nhập file) |
|---|---|---|
| owner, admin, manager | Có | Có |
| accountant | Có | **Không** (403; giao diện hiện "Bạn chỉ có quyền xem.") |
| warehouse, viewer | **Không** (403; mục Marketing bị ẩn) | Không |

Máy chủ kiểm tra lại vai trò ở mỗi request. Dữ liệu tách theo workspace: id của workspace khác luôn 404 hoặc 422 (có test). Tạo/sửa KOC & agency dùng quyền Dữ liệu gốc (cùng nhóm vai trò với quyền ghi Marketing).

---

## 7. Liên kết với phân hệ khác

| Phân hệ | Đọc | Ghi |
|---|---|---|
| Dữ liệu gốc | Đối tác koc/agency (+ `extra.commission_percent` làm hoa hồng mặc định gợi ý), sản phẩm, kho | Chỉ khi nhập file: tạo KOC (đối tác loại koc) cho handle người dùng xác nhận |
| Đơn hàng | Đơn nội bộ (để gắn); công thức đơn nội bộ | Tạo `sales_orders` loại nội bộ (Nháp) khi "Tạo đơn mẫu" |
| Tài chính | Bảng giá vốn (tính giá vốn dòng mẫu) | **Không ghi gì.** Chỉ hiển thị số "Chi phí Marketing" (= thanh toán đã trả trừ hoàn lại trong kỳ) kèm hướng dẫn nhập ở Chi phí/Marketing |
| BI (`services/marketing_kpis.py`) | — | Cung cấp KPI và cảnh báo bên dưới |

**KPI cung cấp cho BI** (kỳ lấy theo bộ lọc BI; có so sánh kỳ trước cho chi phí, GMV, ROI):

| Mã | Ý nghĩa | Đơn vị | Tốt khi |
|---|---|---|---|
| marketing.active_campaigns | Chiến dịch trạng thái Đang chạy | count | tăng |
| marketing.spend | Chi phí đã chi trong kỳ | vnd | giảm |
| marketing.koc_gmv | GMV nội dung Đã đăng/Đã xác minh đăng trong kỳ | vnd | tăng |
| marketing.roi | GMV / chi phí (làm tròn 2 số; **0 khi không tính được**) | units | tăng |
| marketing.outstanding | Công nợ còn phải trả (booking Đã chốt/Đang thực hiện/Đã giao, chỉ phần dương) | vnd | giảm |
| marketing.overdue_payments | Số khoản chờ trả quá hạn (hạn < hôm nay; không tính khoản hoàn lại) | count | giảm |
| marketing.on_time_rate | % booking giao đúng hạn, thang 0–100 | pct | tăng |

**Cảnh báo**:

| Mã | Điều kiện | Mức |
|---|---|---|
| marketing.over_budget | Chiến dịch chưa đóng có ngân sách > 0 và cam kết hoặc đã chi vượt | danger nếu đã chi vượt, ngược lại warning |
| marketing.overdue_payments | Có khoản chờ trả quá hạn (tổng tiền trong thông báo) | danger |
| marketing.booking_late | Booking Đã chốt/Đang thực hiện quá hạn giao | warning |
| marketing.spend_without_content | Booking đã trả tiền nhưng chưa có nội dung Đã đăng/Đã xác minh | warning |
| marketing.overpaid | Booking trả thừa | warning |

Ngưỡng: không có ngưỡng số cấu hình; "quá hạn" = hạn trả/giao nhỏ hơn ngày hôm nay (giờ máy chủ). Trên workspace trống không báo lỗi.

---

## 8. Kiểm thử

Chạy với PostgreSQL thật (`comsflow_test_marketing`). **54 test marketing** (13 engine thuần + 22 API + 19 luồng); toàn bộ bộ test của repo lúc chạy cuối: **384 passed**.

| File | Số test | Phủ |
|---|---|---|
| `test_marketing_engine.py` | 13 | công thức (hoa hồng, còn lại, ROI/CPO/tương tác, phân bổ ngân sách, cờ vượt), máy trạng thái, validate, chặn tất toán/giao, parser file (alias, định dạng số, trích ID từ URL), chọn booking |
| `test_marketing.py` | 22 | ma trận vai trò, cách ly workspace, kỳ ≤ 400 ngày, tài khoản (duy nhất, version, đang dùng), tìm KOC theo handle, chặn xóa đối tác đang dùng, chiến dịch (CRUD, trạng thái, đóng), booking (tham chiếu, vòng đời, chốt, sửa, xóa, hủy, về Nháp), hoa hồng chỉ từ nội dung xác minh, thưởng/hoàn lại, chặn tất toán/giao, quy tắc nội dung |
| `test_marketing_flows.py` | 19 | thanh toán (bất biến, hoàn lại, trả thừa, quá hạn), đối soát + CSV chống chèn công thức, đơn mẫu (tạo/gắn/gỡ), nhập file (xem trước không ghi, upsert, không ghi đè xác minh, tạo tài khoản khi xác nhận, ghép booking, CSV/file hỏng), hiệu quả theo KOC/agency/chiến dịch với số tính tay, tổng quan, ngân sách, agency, KPI/cảnh báo |

Chưa có test giao diện tự động. Đã mở cả 9 trang trên trình duyệt với dữ liệu seed: tải được, không tràn ngang; sau đó chỉ chạy lại `tsc` và test, không mở lại trình duyệt.

---

## 9. Giả định & quyết định cần chủ sản phẩm duyệt

1. **Thưởng** cộng vào "phải trả" (khác công thức gốc nếu không có thưởng thì trùng): để thưởng đã trả không bị tính là trả thừa.
2. **ROI dùng tiền đã chi** (theo ngày trả), GMV theo ngày đăng; chưa chi → ROI "—".
3. **Cam kết** ngân sách = phí cố định (không gồm hoa hồng); cảnh báo vượt cũng tính khi **đã chi** vượt ngân sách.
4. **Hoàn lại** là cách duy nhất đảo khoản đã trả; không cho sửa/xóa khoản đã trả.
5. **Nội dung chỉ thêm khi booking đã chốt**; xác minh khóa số liệu; tất toán cho phép nội dung "Đã đăng" chưa xác minh (không tính hoa hồng).
6. **Giao hàng** yêu cầu đủ số nội dung đã cam kết; muốn giao thiếu phải sửa cam kết (booking Đang thực hiện vẫn sửa được cam kết).
7. **Nhập file không tạo booking**; KOC nhiều booking cùng lúc phải chọn chiến dịch.
8. Quyền ghi Marketing = nhóm owner/admin/manager; kế toán chỉ xem (kể cả thanh toán).
9. Giá vốn hàng mẫu chỉ tham khảo, không vào ngân sách tiền mặt, không tự ghi Tài chính.
10. Số người theo dõi nhập tay, không đồng bộ.

---

## 10. Giới hạn, chưa làm, chưa kiểm chứng

- Không có API TikTok, không có dữ liệu đơn affiliate thật; mọi GMV/đơn là số nhập tay hoặc từ file. Tên cột file TikTok thật là **suy đoán** **[CHƯA KIỂM CHỨNG với file xuất thật]**.
- Không ghi sang Tài chính; không có nhắc việc/thông báo; không có hợp đồng hay duyệt nội dung.
- Hiệu năng với dữ liệu lớn (hàng chục nghìn nội dung) chưa đo; báo cáo tính trong bộ nhớ trên tập đã giới hạn như mục 5 **[CHƯA KIỂM CHỨNG]**.
- Chưa kiểm tra giao diện ở 375px và luồng ghi (tạo/xác minh/thanh toán/nhập file) trên trình duyệt; các luồng này mới được chạy qua test API và script seed **[CHƯA KIỂM CHỨNG trên UI]**.
- Chưa có export báo cáo hiệu quả (chỉ CSV đối soát).
- Điểm lạ phát hiện khi viết tài liệu (chưa sửa, xem cuối tài liệu): 
  - Hệ thống cho lên lịch khoản chờ trả **lớn hơn số còn phải trả** (chỉ cảnh báo khi đánh dấu đã trả gây trả thừa). Dữ liệu seed có trường hợp này (Mai Review: chờ trả hoa hồng 600.000 trong khi còn lại 189.000).
  - Khoản hoàn lại đang chờ có hạn quá khứ được gắn nhãn "Quá hạn" trong danh sách thanh toán nhưng không tính vào KPI/cảnh báo quá hạn.
  - Quy tắc "Chiến dịch đã quá cũ" (kích hoạt chiến dịch kết thúc cách đây > 10 năm) là kiểm tra tuỳ ý, ít giá trị.
  - Tạo đơn mẫu sao chép logic đánh số/ghi dòng của Orders thay vì gọi lại; nếu Orders đổi quy tắc, hai nơi có thể lệch.
  - KPI ROI trả 0 khi không tính được, không phân biệt được với ROI thật bằng 0.

---

## 11. Kịch bản test thủ công với dữ liệu demo

### Chuẩn bị
```
cd backend
uv run python scripts/seed_demo.py       # tuỳ chọn nhưng nên chạy trước (tạo KOC-LINH, bảng giá vốn MIU88...)
uv run python scripts/seed_marketing.py  # an toàn chạy lại: đã có thì bỏ qua
```
Đăng nhập `http://localhost:5173` bằng `demo@example.com` / `demo-pass-123`. Đặt thanh kỳ = **tháng hiện tại** (mặc định). Số dưới đây tính cho dữ liệu seed trong cùng tháng; hai khoản "quá hạn" chỉ có nếu seed chạy sau ngày mùng 3 của tháng.

**Dữ liệu seed** (mã chiến dịch có đuôi `yymm`, vd `LAUNCH-2611`):
- 2 agency: AG-SAO "Sao Media (agency)", AG-VIRAL "Viral Vibes (agency)". 6 KOC: KOC-LINH (`linh.beauty`), KOC-MAI (`mai.review`), KOC-HUNG (`hung.mombaby`), KOC-TRANG (`trang.live`), KOC-NAM (`nam.daily`), KOC-BICH (`bich.fashion`). KOC-LINH có sẵn từ seed_demo nên tên là "KOC Linh Beauty".
- Chiến dịch: `LAUNCH-yymm` (ngân sách 30.000.000, Đang chạy), `SALE-yymm` (8.000.000, Đang chạy), `BACK2SCHOOL-yymm` tháng trước (6.000.000, Đã đóng).
- Booking (phí; hoa hồng; trạng thái): LAUNCH: Linh 3.000.000/8% (qua Sao), Mai 2.000.000/10%, Hùng 1.500.000/12% (qua Viral, **quá hạn giao** hôm qua), Trang 4.000.000/5% (qua Sao), Nam 800.000 (Nháp), Bích 500.000 (Đã hủy). SALE: Linh 5.000.000/5%, Hùng 4.000.000/6%. BACK2SCHOOL: Nam đã tất toán (phải trả 1.630.000).
- Nội dung đã nhập từ file (7 dòng; 1 dòng `unknown.creator` bị bỏ): Linh 2 video GMV 5.450.000 + 3.020.000 (đã xác minh), Mai 1.890.000 (đã xác minh) + 2.360.000 (Đã đăng) + 1 follow-up nhập tay 760.000, Hùng 710.000, Trang 9.900.000 (đã xác minh) + 6.180.000. Nội dung Dự kiến: 1 LIVE của Linh, 1 video của Linh (SALE).
- Thanh toán đã trả: Linh 1.500.000, Mai 2.000.000, Hùng 700.000, Linh-SALE 2.500.000. Chờ trả: Linh 1.500.000 (hạn hôm nay), Mai hoa hồng 600.000 (quá hạn), Trang 4.000.000 (quá hạn).
- 2 đơn mẫu (Linh: giá vốn 64.800; Mai: 147.400).

### A. Tổng quan
1. Mở **Marketing > Tổng quan & hiệu quả**. Kỳ: tháng seed. *Kỳ vọng*: Chiến dịch đang chạy **2**; Chi phí đã chi **6.700.000 ₫**; GMV **30.270.000 ₫** (574 đơn); ROI **4,52x**, CPO 11.672 ₫; Công nợ phải trả **14.161.600 ₫**; Khoản quá hạn **2** (4.600.000 ₫); Giao đúng hạn "—"; nội dung được tính 8 (7 từ file, 1 nhập tay).
2. Xem xếp hạng: Top ROI đứng đầu Mai Review (≈2,5x), sau đó KOC Linh Beauty (2,12x); "ROI thấp" đứng đầu Hùng Mom&Baby (1,01x). Đổi kỳ sang tháng trước: chỉ còn dữ liệu BACK2SCHOOL (chi 1.630.000 ngày trả trong tháng đó nếu có; GMV 4.300.000).

### B. KOC & tài khoản
3. **KOC & tài khoản TikTok**: thấy 6 KOC (kèm KOC khác từ seed_demo nếu có). Gõ `linh.beauty` ở ô tìm → còn KOC Linh.
4. Bấm **+ Tài khoản** cho KOC-BICH: handle `@bich.second`, người theo dõi `5000` → lưu. *Kỳ vọng*: handle hiện `@bich.second` (chữ thường, không @), người theo dõi 5.000.
5. *Phủ định*: thêm tài khoản `linh.beauty` cho KOC-MAI → báo `Handle @linh.beauty đã tồn tại trong workspace.` Nhập `bad handle!` → báo `Handle không hợp lệ.` / "Handle chỉ gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang (bỏ @)."
6. Xóa `@linh.beauty` (thùng rác → xác nhận) → báo `Tài khoản đang gắn với 2 booking. Hãy đặt trạng thái Ngừng dùng thay vì xóa.` Xóa `@bich.second` → thành công.

### C. Agency
7. **Agency**: Sao Media: 3 booking, 2 KOC, phí cố định 12.000.000, phải trả 13.172.600, đã trả 4.000.000, còn lại 9.172.600. Viral Vibes: 2 booking, 1 KOC, phí 5.500.000, phải trả 5.500.000, đã trả 700.000, còn 4.800.000. Mở mũi tên → bảng booking; **Chi tiết** mở cửa sổ booking.

### D. Chiến dịch & booking (vòng đời đầy đủ)
8. **Booking & chiến dịch**: `SALE-yymm` có nhãn đỏ **Vượt ngân sách** (cam kết 9.000.000 / ngân sách 8.000.000); `LAUNCH-yymm` cam kết 11.300.000, đã chi 4.200.000.
9. **Tạo chiến dịch**: mã `test1`, tên "Test", ngày kết thúc **trước** ngày bắt đầu → báo `Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.` Sửa lại (cả tháng, ngân sách `1000000`) → tạo xong, mã thành `TEST1`, trạng thái **Nháp**.
10. Chọn `TEST1` → **Thêm booking**: KOC-NAM, phí `1500000`, hoa hồng `10`, 1 video, **để trống hạn giao** → tạo (Nháp). **Chi tiết > Chốt booking** → báo `Chiến dịch TEST1 đang ở trạng thái 'Nháp': chỉ chốt booking khi chiến dịch đang chạy.` và `Cần đặt hạn giao trước khi chốt booking.`
11. Đóng cửa sổ; **Kích hoạt** TEST1. Mở booking > **Sửa booking** đặt hạn giao = cuối tháng → lưu. **Chốt booking** → "Đã chốt". Quay lại bảng chiến dịch: TEST1 cam kết 1.500.000 > ngân sách 1.000.000 → **Vượt ngân sách**; trang **Ngân sách** hiện khung cảnh báo đỏ cho TEST1.
12. *Phủ định (máy trạng thái)*: trong booking Đã chốt chỉ thấy nút Bắt đầu thực hiện / Về Nháp / Hủy (không có Tất toán). **Bắt đầu thực hiện**. Bấm **Đánh dấu đã giao** → báo `Mới có 0/1 Video đã đăng.`
13. **Thêm nội dung**: loại Video, ID `TEST-1`, ngày đăng hôm nay, trạng thái Đã đăng, lượt xem 10000, thích 500, bình luận 50, chia sẻ 50, đơn 10, GMV `5000000` → lưu (nguồn "Nhập tay"). **Đánh dấu đã giao** → thành công (Đã giao).
14. Phải trả vẫn **1.500.000** (hoa hồng 0 vì chưa xác minh). Bấm **Xác minh** nội dung (đọc hộp xác nhận) → hoa hồng **500.000** (10% × 5.000.000), tổng phải trả **2.000.000**.
15. **Tất toán** → báo `Còn chênh lệch thanh toán 2.000.000 ₫ (phải trả − đã trả phải bằng 0).`
16. **Thêm khoản** (trong booking): loại Phí cố định, số tiền `1500000`, tích "Đã trả rồi", ngày hôm nay → còn lại 500.000. Thêm khoản Hoa hồng `500000` đã trả → còn lại 0. **Tất toán** → "Đã tất toán". Booking giờ không còn nút ghi; không sửa/xóa được nội dung hay thanh toán.
17. *Đóng chiến dịch*: mở lại bảng chiến dịch, **Đóng** TEST1 → thành công (không còn booking mở). Thử **Đóng** `LAUNCH` → báo `Còn N booking chưa tất toán hoặc chưa hủy: ...`.

### E. Nội dung
18. **Video / LIVE / Follow-up**: lọc Trạng thái = Đã đăng → thấy video 2.360.000 của Mai. Bấm **Xác minh** → Mai: hoa hồng 10% × (1.890.000 + 2.360.000) = 425.000, tổng phải trả 2.425.000 (kiểm ở Đối soát). Dòng đã xác minh **không có** nút sửa/xóa. **Bỏ xác minh** → trở về như cũ.
19. Thêm nội dung cho booking Nháp (Nam trong LAUNCH) hoặc booking Đã hủy (Bích): ô Booking không liệt kê chúng (chỉ booking Đã chốt/Đang thực hiện/Đã giao).

### F. Nhập file (TikTok Data Center)
20. Tạo file `tt.csv`:
```
Tài khoản,ID video,Ngày đăng,Lượt xem,Thích,Bình luận,Chia sẻ,Đơn hàng,GMV
mai.review,7399990000000001,2026-11-10,12000,600,40,20,8,1500000
ghost.creator,7399990000000002,2026-11-10,100,1,0,0,0,0
```
(đổi ngày về trong tháng seed). **TikTok Data Center** → chọn file → **Xem trước**. *Kỳ vọng*: Tạo mới **1**, Handle chưa biết **1** (`@ghost.creator`), cột nhận diện hiển thị; chưa có gì được ghi (vào trang Video/LIVE: chưa thấy ID 7399990000000001).
21. Bấm **Nhập dữ liệu** → xác nhận. *Kỳ vọng*: tạo 1, bỏ qua 1; trang Video/LIVE có nội dung mới của Mai, trạng thái Đã đăng, nguồn "Từ file đã nhập"; lịch sử có 1 dòng.
22. Chọn lại đúng file, xem trước → "Không đổi 1". Sửa lượt xem thành `15000` → xem trước "Cập nhật 1" → nhập. Xác minh nội dung đó, đổi file thành `20000` → xem trước báo "Đã xác minh (giữ nguyên)" và nhập xong số liệu vẫn 15.000.
23. Tích "Tạo KOC và tài khoản @ghost.creator" rồi nhập → ở trang KOC xuất hiện KOC mới `KOC-GHOST-CREATOR` với tài khoản `@ghost.creator`; kết quả vẫn **không** nhập nội dung của handle này và **không** có booking mới.
24. *Phủ định*: tải file `.pdf` → báo `Chỉ hỗ trợ file .xlsx hoặc .csv.`; CSV chỉ có cột `handle,views` → báo `Thiếu cột ID video hoặc URL: ...`; CSV có `abc` ở cột Lượt xem → dòng lỗi `Lượt xem: 'abc' không phải số`.

### G. Đơn mẫu
25. **Đơn hàng mẫu**: thấy 2 đơn (Linh, Mai); tổng giá vốn 212.200 ₫ (nếu đã chạy seed_demo để có giá vốn).
26. **Tạo đơn mẫu**: booking Hùng (LAUNCH), dòng `MIU88` SL `1` → tạo. *Kỳ vọng*: đơn mới số dạng `NB-yyyymmdd-00N`, trạng thái Nháp, giá vốn 32.400. Vào **Đơn hàng > Đơn sỉ & nội bộ > Đơn nội bộ** thấy đơn có mục đích "Gửi mẫu KOC KOC-HUNG - LAUNCH-yymm".
27. **Gắn đơn có sẵn**: chọn booking Trang + đơn "Gửi mẫu cho KOC" của seed_demo (nếu còn) → thành công. Gắn lại cùng đơn cho booking khác → `Đơn này đã được gắn với một booking.`
28. **Gỡ** một liên kết → xác nhận → liên kết mất, đơn vẫn còn ở Đơn hàng.
29. *Phủ định*: Tạo đơn mẫu với dòng mã trống/không có dòng nào → báo lỗi 422 từ quy tắc đơn nội bộ.

### H. Thanh toán & đối soát
30. **Đối soát & thanh toán > Thanh toán**: tích "Chỉ khoản quá hạn" → 2 khoản (Mai hoa hồng 600.000, Trang 4.000.000), nhãn đỏ "Quá hạn", thẻ Quá hạn 4.600.000.
31. Trên khoản của Trang bấm **Đã trả**, đặt ngày = hôm nay → lưu. Khoản chuyển "Đã trả", hết nhãn quá hạn. Bấm **Hoàn lại** → xác nhận → xuất hiện khoản "Hoàn lại" cùng số tiền (đảo khoản), khoản gốc vẫn "Đã trả". Bấm **Hoàn lại** lần nữa trên khoản gốc → báo `Khoản này đã được hoàn lại.` (nút vẫn hiện, máy chủ từ chối). *Kiểm*: Đối soát — còn lại của Trang tăng trở lại.
32. *Phủ định*: ngày trả trong tương lai bị trình duyệt chặn (ô ngày có max = hôm nay); khoản đã trả không có nút Sửa/Hủy.
33. **Ghi nhận khoản thanh toán**: booking Hùng-SALE, loại Phí cố định `9000000`, tích đã trả → lưu; thông báo vàng `... Đã trả vượt phải trả 5.000.000 ₫ (trả thừa)...`. Tab **Đối soát công nợ**: dòng Hùng-SALE có nhãn "Trả thừa"; thẻ Trả thừa > 0.
34. Tab Đối soát: tích "Chỉ booking còn chênh lệch / có vấn đề"; bấm **Xuất CSV** → file `doi-soat-koc.csv` mở bằng Excel đọc đúng tiếng Việt, có dòng TỔNG.

### I. Ngân sách
35. **Ngân sách & chi phí**: khung đỏ cảnh báo `Chiến dịch SALE-yymm vượt ngân sách (cam kết 9.000.000 ₫ / đã chi 2.500.000 ₫ ...)` (số đã chi thay đổi sau các bước trước). "Chi phí Marketing đã chi" = tổng thanh toán đã trả trừ hoàn lại trong kỳ (với seed nguyên bản: **6.700.000 ₫**, toàn bộ là Phí cố định) cùng câu hướng dẫn ghi nhận ở Tài chính > Chi phí (Owner/Admin có link). Bảng theo tháng: ngân sách 38.000.000 (30.000.000 + 8.000.000 phân bổ vào tháng). Kiểm tra trong Tài chính > Chi phí: **không** có khoản nào tự động xuất hiện.

### J. Phân quyền & xung đột
36. Ở **Dữ liệu gốc > Tài khoản** tạo/mời người dùng vai trò **accountant**; đăng nhập: thấy toàn bộ trang Marketing, có ghi chú "Bạn chỉ có quyền xem.", không có nút tạo/sửa/xác minh/thanh toán/nhập file. Vai trò **viewer** hoặc **warehouse**: không thấy mục Marketing.
37. Vai trò **manager**: ghi được như owner.
38. *Xung đột phiên bản*: mở cùng một booking ở 2 tab; ở tab A chuyển trạng thái; ở tab B (chưa tải lại) bấm chuyển trạng thái → báo `Booking đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.`; dữ liệu tự tải lại.
39. *Xóa đối tác đang dùng*: ở Dữ liệu gốc > Đối tác, xóa KOC-NAM → báo `Đối tác đang dùng trong Marketing/KOC (2 booking, 1 tài khoản TikTok). Hãy chuyển sang Ngừng dùng thay vì xóa.` (KOC-LINH có đơn nội bộ nên sẽ nhận thông báo của Orders thay vì của Marketing).
40. *Booking đã hủy*: booking Bích (Đã hủy) → Chi tiết: hiển thị lý do, phải trả 0, không có nút ghi, không thêm được thanh toán/nội dung.
