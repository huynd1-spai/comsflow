# Phân hệ 06 – Hàng hoàn / Reverse Operations

Tài liệu dành cho chủ sản phẩm để kiểm thử bằng tay. Mọi nội dung dựa trên mã nguồn trong `backend/app/{models_returns.py, engines/returns*.py, services/returns*.py, routers/returns.py}`, `backend/tests/test_returns*.py`, `backend/scripts/seed_returns.py` và `frontend/src/pages/returns/*`. Chỗ nào **chưa kiểm chứng** được ghi rõ là “(chưa kiểm chứng)”.

---

## 1. Mục tiêu & phạm vi

Luồng nghiệp vụ: **Xuất kho/WMS → Hàng hoàn → Tài chính**. Phân hệ quản lý kiện hàng bị hoàn/hủy từ lúc dự kiến, nhận về kho, kiểm đếm, xử lý hậu mãi (nhập lại kho, sửa, tiêu hủy, trả NCC, khiếu nại ĐVVC) đến khi đóng hồ sơ; có đối soát và báo cáo tỷ lệ hoàn.

| Mục trong mindmap | Đã làm | Màn hình |
|---|---|---|
| Nhập dữ liệu hoàn / hủy | Nhập từ file Excel/CSV (tiêu đề cột linh hoạt) có xem trước; tạo hồ sơ dự kiến từ đơn đã hoàn/hủy trong module Đơn hàng; không tạo trùng | `/returns/import` |
| Nhận kiện chưa kiểm | Quét mã vận đơn: khớp hồ sơ dự kiến, báo quét trùng, hoặc ghi nhận kiện “ngoài dự kiến”; danh sách chờ kiểm có tuổi kiện | `/returns/receiving` |
| Trạm kiểm đếm | Ghi nhận từng dòng hàng: thực nhận / tốt / hỏng / thiếu + tình trạng; lưu tiến độ; hoàn tất kiểm đếm; hiện chênh lệch so với dự kiến | `/returns/inspection` |
| Đối soát giao hoàn | Chưa về quá hạn, nhận ngoài dự kiến, lệch số lượng, đơn hoàn chưa có hồ sơ, tuổi kiện | `/returns/reconcile` |
| Cấu hình tình trạng | Danh mục tình trạng hàng và lý do hoàn/hủy (có thể sửa, ngừng dùng) | `/returns/config` |
| Xử lý hậu mãi | Chọn hướng xử lý từng dòng, nhập lại kho (ghi sổ kho chung), khiếu nại ĐVVC, đánh dấu đã xử lý, đóng hồ sơ, lịch sử | `/returns/aftercare` |
| Báo cáo & tỷ lệ hoàn | Tỷ lệ hoàn theo kênh/mã SP/lý do/ĐVVC/tuần, tỷ lệ thu hồi, thiệt hại ước tính | `/returns` |

**Không làm / không có** (xem thêm mục 10): kết nối API sàn hoặc ĐVVC; tải ảnh/bằng chứng lên hệ thống; in tem/phiếu; xuất file báo cáo; hạch toán sang Tài chính (P&L); thao tác xóa hồ sơ.

---

## 2. Màn hình & chức năng

Người dùng chỉ có quyền xem sẽ thấy thông báo “Bạn chỉ có quyền xem module Hàng hoàn…” (riêng trang Cấu hình: “Bạn chỉ có quyền xem. Chỉ Quản lý trở lên được chỉnh cấu hình này.”) và các nút ghi bị ẩn. Kỳ báo cáo lấy từ thanh chọn kỳ trên cùng (không có bộ chọn kỳ riêng).

### 2.1 Báo cáo & tỷ lệ hoàn (`/returns`)
- Dải nhãn: số kiện chờ kiểm, hồ sơ chờ quyết định, kiện dự kiến chưa về, giá trị khiếu nại đang mở (bấm để sang màn tương ứng).
- 6 thẻ số: **Tỷ lệ hoàn**, **Số lượng hoàn**, **Tỷ lệ thu hồi nhập kho**, **Thiệt hại (ước tính)**, **Giá trị thu hồi (ước tính)**, **Khiếu nại ĐVVC đang mở**.
- Cảnh báo vàng nếu có dòng hàng chưa có giá vốn trong Tài chính.
- Biểu đồ tỷ lệ hoàn theo tuần + bảng tuần; biểu đồ hoàn theo lý do + bảng; bảng theo kênh, theo ĐVVC, theo mã sản phẩm (tối đa 100 mã).
- Ghi chú cuối trang nói rõ công thức và “ước tính”.

### 2.2 Nhập dữ liệu hoàn / hủy (`/returns/import`) – cần quyền ghi
**Khối 1 – Từ file Excel/CSV**
1. Chọn file `.xlsx/.xlsm/.csv/.txt`; tùy chọn “Kênh mặc định” (dùng khi file không có cột kênh).
2. Bấm **Xem trước**: hiện sheet, dòng tiêu đề, các cột nhận diện, cảnh báo, số dòng lỗi (tối đa 8 dòng lỗi được liệt kê), tóm tắt (hồ sơ mới / bổ sung dòng / đã có) và bảng các nhóm (tối đa 500 nhóm hiển thị).
3. Bấm **Tạo hồ sơ hoàn dự kiến** để ghi (nút bị khóa nếu không có gì mới). Kết quả: “Đã tạo N hồ sơ mới, bổ sung M dòng hàng, bỏ qua K hồ sơ đã có.”
- Xem trước **không ghi** dữ liệu. Nhập lại cùng file không tạo trùng.

**Khối 2 – Tạo từ đơn đã hoàn/trả (module Đơn hàng)**
1. Chọn kênh (TikTok/Shopee), tùy chọn “Gồm cả đơn Đã hủy”; kỳ lấy theo thanh kỳ trên cùng.
2. **Xem trước**: bảng đơn, mỗi dòng có ô tích (mặc định tích các đơn chưa có hồ sơ).
3. **Tạo N hồ sơ đã chọn**.
- Cuối trang: 10 hồ sơ “dự kiến” mới tạo gần đây.

### 2.3 Nhận kiện chưa kiểm (`/returns/receiving`)
- Ô quét tự động focus; gõ/quét mã vận đơn **hoặc mã đơn hàng** rồi **Enter** (hoặc nút **Nhận kiện**); chọn kho nhận (tùy chọn). Sau mỗi lần: ô được xóa và focus lại, có tiếng bíp (khác nhau theo kết quả; chưa nghe thử được).
- Ba kết quả hiển thị khung lớn:
  - xanh **ĐÃ NHẬN – KHỚP HỒ SƠ**;
  - vàng **ĐÃ QUÉT TRƯỚC ĐÓ**;
  - xanh dương **KIỆN NGOÀI DỰ KIẾN – ĐÃ GHI NHẬN**;
  - đỏ **LỖI** khi server báo lỗi (ví dụ mã trống).
- Cột phải: số kiện chờ kiểm, số còn dự kiến về, tuổi kiện theo nhóm (0-3, 4-7, 8-14, 15-30, >30 ngày), 15 lượt quét gần nhất.
- Bảng “Đã nhận, chưa kiểm xong”, kiện lâu nhất xếp trước; bấm số hồ sơ để sang Trạm kiểm đếm.

### 2.4 Trạm kiểm đếm (`/returns/inspection`)
- Bên trái: ô quét “Mã vận đơn để mở phiếu kiểm” + nút **Mở phiếu**; danh sách **Hàng chờ kiểm** (kiện đã nhận/đang kiểm, cũ nhất trước, có nhãn tuổi và nhãn “Lạ” cho kiện ngoài dự kiến).
  - Nếu mã không nằm trong hàng chờ, màn hình giải thích: hồ sơ đó đang ở trạng thái nào, hoặc “Không có kiện nào khớp mã … Hãy nhận kiện ở màn ‘Nhận kiện chưa kiểm’ trước.”
- Bên phải (phiếu kiểm): thông tin hồ sơ, **Lý do hoàn / hủy** (chọn), **Ghi chú kiểm đếm** (chỉ văn bản, không ảnh), bảng dòng hàng:
  - cột Dự kiến (chỉ đọc), ô nhập **Thực nhận / Tốt / Hỏng / Thiếu**, chọn **Tình trạng**, cột **Chênh lệch** = (Tốt + Hỏng) − Dự kiến;
  - dòng nào Tốt + Hỏng + Thiếu ≠ Thực nhận được tô hồng kèm dòng cảnh báo;
  - nút **Đủ, tốt** (điền nhanh = số dự kiến, nguyên vẹn), biểu tượng thùng rác xóa dòng thêm tay (dòng có dự kiến > 0 không xóa được);
  - **Thêm / tách dòng** (dòng mới có dự kiến = 0; dùng để tách hàng tốt/hỏng của cùng SP).
- Nút **Lưu tiến độ** (cho phép số liệu chưa khớp, hồ sơ sang “Đang kiểm”) và **Hoàn tất kiểm đếm** (kiểm tra quy tắc, sang “Đã kiểm”). Sau khi kiểm xong có nút **Mở lại kiểm đếm** (không còn nếu đã nhập kho).

### 2.5 Đối soát giao hoàn (`/returns/reconcile`)
- Ô “Quá hạn sau (ngày)” (mặc định 7) và tích “Tính cả đơn hủy”.
- 7 thẻ: hồ sơ dự kiến, đã về kho (+ tỷ lệ), chưa về > N ngày, nhận ngoài dự kiến, hồ sơ lệch số lượng (thiếu/thừa), hàng hỏng khi kiểm, đơn hoàn chưa có hồ sơ.
- Các bảng: chưa về quá hạn; nhận ngoài dự kiến; lệch số lượng sau kiểm đếm; đơn đã hoàn trong module Đơn hàng nhưng chưa có hồ sơ (link “Tạo hồ sơ →”); 2 biểu đồ cột tuổi (hồ sơ chưa về; kiện đã nhận chưa kiểm — cả hai tính trên mọi kỳ).

### 2.6 Xử lý hậu mãi (`/returns/aftercare`)
- 4 thẻ: chờ quyết định, chờ kiểm đếm, hồ sơ đang mở, khiếu nại ĐVVC đang mở.
- Tab: **Chờ xử lý** (đã kiểm), **Đang khiếu nại** (claim đã gửi), **Chờ bồi thường** (claim được chấp nhận), **Đã xử lý**, **Đã đóng**. Bấm số hồ sơ để mở chi tiết bên phải.
- Chi tiết: bảng dòng hàng với ô chọn **Hướng xử lý** (Nhập lại kho chỉ hiện nếu tình trạng cho phép; Sửa chữa, Tiêu hủy, Trả nhà cung cấp, Khiếu nại ĐVVC) và nút **Nhập kho** kèm ô số lượng (để trống = nhập hết số tốt còn lại).
- Khung **Khiếu nại đơn vị vận chuyển**: nhập số tiền, lý do, bằng chứng (ghi chú) → **Gửi khiếu nại**; sau đó **Được chấp nhận / Bị từ chối**, rồi **Ghi nhận đã bồi thường** (để trống số tiền = đúng số khiếu nại).
- Nút **Đánh dấu đã xử lý**, **Đóng hồ sơ** (có hộp xác nhận nói rõ: không sửa được nữa, lịch sử được giữ), **Mở lại để chỉnh sửa**. Cuối trang là **Lịch sử xử lý**.

### 2.7 Cấu hình tình trạng (`/returns/config`)
- Hai bảng: **Tình trạng hàng hoàn** (tên, mã, có nhập lại kho không, hướng xử lý mặc định, thứ tự, đang dùng/ngừng) và **Lý do hoàn / hủy** (tên, mã, bên chịu trách nhiệm: Khách hàng / Shop-sản xuất / Đơn vị vận chuyển).
- **Thêm / Sửa** qua hộp thoại; mã tự sinh từ tên khi thêm mới. Không có nút xóa; chỉ bỏ tích “Đang sử dụng”.
- Dữ liệu mặc định (tự tạo ở lần dùng đầu của workspace):
  - Tình trạng: Nguyên vẹn (nhập kho; mặc định Nhập lại kho), Lỗi nhẹ (Sửa chữa), Hư hỏng (Tiêu hủy), Thiếu hàng (nhập kho; mặc định Nhập lại kho), Sai hàng (chưa quyết định), Mất kiện (Khiếu nại ĐVVC).
  - Lý do: Khách đổi ý, Sai size, Khách không nhận, Hàng không đúng mô tả (khách); Lỗi sản xuất, Giao sai hàng (shop); Giao thất bại, Hư hỏng khi vận chuyển, Thất lạc / mất kiện (ĐVVC).

---

## 3. Logic nghiệp vụ

### 3.1 Trạng thái hồ sơ
`Dự kiến hoàn (expected)` → `Đã nhận, chưa kiểm (received)` → `Đang kiểm (inspecting)` → `Đã kiểm (inspected)` → `Đã xử lý (resolved)` → `Đã đóng (closed)`; ngoài ra `Đã hủy (cancelled)`.

| Từ | Sang | Cách thực hiện |
|---|---|---|
| expected | received | quét mã (hoặc nút nhận thủ công qua API) |
| received | inspecting | **Lưu tiến độ** |
| received/inspecting | inspected | **Hoàn tất kiểm đếm** |
| inspected | inspecting | **Mở lại kiểm đếm** (chặn nếu đã nhập kho; đặt lại mọi hướng xử lý về “chưa quyết định”) |
| inspected | resolved | **Đánh dấu đã xử lý** |
| resolved | inspected | **Mở lại để chỉnh sửa** |
| resolved | closed | **Đóng hồ sơ** |
| expected/received/inspecting | cancelled | hủy, bắt buộc có lý do, chỉ khi chưa nhập kho |

`closed` và `cancelled` là **bất biến**: mọi thao tác sửa trả lỗi 409. Sai trạng thái → “Không thể {việc} khi hồ sơ ở trạng thái “…”.” (HTTP 409).

Mọi thao tác sửa hồ sơ phải gửi `version`; nếu người khác vừa sửa → 409 “Hồ sơ vừa được người khác cập nhật. Hãy tải lại rồi thao tác tiếp.” (kèm bản hiện hành). Mọi thao tác ghi một dòng **lịch sử** và một dòng **audit**.

### 3.2 Kiểm đếm – bất biến
Mỗi dòng khi hoàn tất kiểm đếm: **Tốt + Hỏng + Thiếu = Thực nhận**, các số nguyên không âm, và nếu Thực nhận > 0 phải chọn tình trạng. Lưu tiến độ chỉ kiểm tra số không âm.
- Thực tế tại kho = Tốt + Hỏng. **Chênh lệch = (Tốt + Hỏng) − Dự kiến.**
- Ví dụ: dự kiến 2, thực nhận 3 = tốt 2 + hỏng 1 → chênh lệch +1. Ví dụ khác: dự kiến 3, tốt 2, hỏng 0, thiếu 1 (thực nhận 3) → chênh lệch −1.
- Kiện thất lạc/không có hàng: ghi Thực nhận = Thiếu = N, tốt = hỏng = 0, tình trạng “Mất kiện”.
- Thông báo lỗi người dùng thấy (HTTP 422): “Chưa thể hoàn tất kiểm đếm.” kèm chi tiết, ví dụ:
  - “Dòng MIU25 / Đen M: tốt (1) + hỏng (1) + thiếu (0) = 2, phải bằng số thực nhận (3).”
  - “Dòng …: chưa chọn tình trạng hàng.”
  - “Kiện chưa có dòng hàng nào để kiểm. Hãy thêm ít nhất một dòng.”
- Khi hoàn tất, hệ thống **tự đề xuất hướng xử lý** theo mặc định của tình trạng (chỉ khi dòng còn “chưa quyết định”; đề xuất “Nhập lại kho” bị bỏ nếu tình trạng không nhập kho được hoặc không có hàng tốt).

### 3.3 Nhập lại kho
- Chỉ khi tình trạng “được nhập lại kho” và có hàng tốt. Số nhập ≤ (Tốt − đã nhập). Có thể nhập từng phần.
- Ghi sổ kho chung `StockMovement` (lý do `return_restock`, `ref_type=return_case`, `ref_key = return_restock:<id dòng>:<tổng đã nhập sau lần này>`), kèm giá vốn đơn vị nếu tính được.
- **Ví dụ:** dòng MIU25, tốt 2. Bấm Nhập kho (trống) → tồn +2, “2/2”. Bấm lại → lỗi 409 “Dòng MIU25 đã nhập kho đủ 2/2.” và tồn vẫn +2 (không cộng đôi). Nếu nhập 3 → 422 “Chỉ còn 2 hàng tốt có thể nhập kho (đã nhập 0/2).”
- Các lỗi khác: “Dòng X: tình trạng này không được phép nhập lại kho.”; “Dòng X: không có hàng tốt để nhập lại kho.”; “Số lượng nhập kho phải lớn hơn 0.”; dòng đang chọn hướng khác → “…đang chọn hướng “Tiêu hủy”, hãy đổi sang “Nhập lại kho” trước.”
- Dòng đã nhập kho thì không đổi sang hướng khác được: “Dòng X: đã nhập kho N nên không thể đổi hướng xử lý.”
- Hướng Sửa chữa/Tiêu hủy/Trả NCC/Khiếu nại **không ghi sổ kho** (hàng hoàn chưa từng được cộng vào tồn).

### 3.4 Đánh dấu đã xử lý / đóng
- Đã xử lý: mọi dòng phải có hướng xử lý (“Dòng X: chưa chọn hướng xử lý.”) và dòng “Nhập lại kho” phải nhập đủ (“Dòng X: còn N hàng tốt chưa nhập kho.”).
- Đóng hồ sơ: bị chặn khi khiếu nại đang “Đã gửi” hoặc “Được chấp nhận” → 409 “Khiếu nại đơn vị vận chuyển chưa kết thúc (chờ duyệt hoặc chờ bồi thường). Hoàn tất khiếu nại trước khi đóng hồ sơ.” (đóng được nếu chưa khiếu nại, bị từ chối hoặc đã được bồi thường).
- Hủy: “Cần ghi lý do hủy hồ sơ.” (< 3 ký tự) / “Hồ sơ đã có hàng nhập lại kho nên không thể hủy.”

### 3.5 Khiếu nại ĐVVC
`Chưa khiếu nại → Đã gửi → Được chấp nhận | Bị từ chối`; `Được chấp nhận → Đã được bồi thường`; `Bị từ chối → Đã gửi` (gửi lại).
- Gửi: số tiền > 0 (“Số tiền khiếu nại phải lớn hơn 0.”) và có ghi chú (“Cần ghi chú bằng chứng / lý do khiếu nại.”) – lỗi tổng quát “Khiếu nại không hợp lệ.”
- Sai thứ tự: “Khiếu nại phải được chấp nhận trước khi ghi nhận bồi thường (hiện: “Đã gửi khiếu nại”).” hoặc “Không thể chuyển khiếu nại từ “…” sang “…”.”
- Bằng chứng chỉ là ghi chú văn bản.

### 3.6 Quét nhận kiện
- Chuẩn hóa mã: bỏ khoảng trắng, in hoa. Tìm theo mã vận đơn, rồi theo mã đơn hàng.
- Khớp hồ sơ “dự kiến” → chuyển “Đã nhận”. Hồ sơ đã nhận trước đó (hoặc đã hủy/đóng…) → kết quả **duplicate**: “Mã X đã quét trước đó lúc HH:MM dd/mm: hồ sơ RT-… đang ở trạng thái “…”.” (không thay đổi gì). Không tìm thấy → tạo hồ sơ mới `unmatched` (nguồn “Quét kho”, không có dòng hàng): “Mã X không có trong danh sách dự kiến: đã tạo hồ sơ RT-… (đánh dấu “không khớp”).”
- Mã trống → 422 “Chưa nhập mã vận đơn.”

### 3.7 Nhập dữ liệu (file / đơn)
- Nhận diện cột (không phân biệt dấu/hoa thường): mã vận đơn, mã đơn hàng, kênh, lý do, SKU/sản phẩm, phân loại, số lượng, ngày, ĐVVC; tìm dòng tiêu đề trong 30 dòng đầu; cần ít nhất cột vận đơn hoặc đơn hàng + 1 cột khác.
- Số lượng trống = 1; ngày trống = hôm nay; lý do được khớp với danh mục lý do theo tên (không khớp: lưu nguyên văn, “chưa phân loại”).
- Dòng lỗi bị bỏ qua và báo: “Thiếu cả mã vận đơn và mã đơn hàng.”, “Số lượng không hợp lệ: x.”, “Ngày không hợp lệ: x.”. Lỗi file: “Chỉ hỗ trợ file .xlsx hoặc .csv.”, “Không tìm thấy dòng tiêu đề có cột Mã vận đơn hoặc Mã đơn hàng.” (422).
- **Chống trùng:** một hồ sơ cho mỗi mã vận đơn (hoặc mỗi mã đơn khi không có vận đơn). Hồ sơ đã có ở trạng thái “dự kiến” → chỉ **bổ sung** dòng SKU mới; ở trạng thái khác → bỏ qua. Dòng lặp y hệt trong cùng file bị bỏ.
- Từ đơn hàng: Shopee lấy số lượng từ cột “Số lượng sản phẩm được hoàn trả” nếu > 0, không thì cả số lượng dòng; TikTok dòng hoàn không có số lượng tính 1.
- **Ví dụ file:** 6 dòng dữ liệu = SPX001 (MIU25-SET×2), SPX001 (MIU68-COC×1), SPX002 (MIU88×1), SPX001 lặp lại dòng đầu, 1 dòng không có mã, 1 dòng số lượng “abc” → xem trước: 2 hồ sơ mới, 4 sản phẩm, 1 dòng trùng, 2 dòng lỗi (đúng như test).

### 3.8 Công thức báo cáo
- **Tỷ lệ hoàn = số lượng hoàn ÷ số lượng bán cùng kỳ** (số bán lấy từ sổ bán hàng chung `units_sold_by_day_code`). Số lượng hoàn của một dòng = số dự kiến (nếu = 0 thì lấy số ghi nhận). Hồ sơ hủy không tính; hồ sơ tính theo “ngày hoàn”.
  - Ví dụ (từ test): bán 10 MIU88 trên TikTok + 5 trên Shopee = 15; hoàn 2 (TikTok) + 3 (Shopee) = 5 → 5/15 = **33,3%**; TikTok 2/10 = 20%, Shopee 3/5 = 60%.
  - Không có số bán trong kỳ → hiện “—” (không chia cho 0). Với Shopee số bán đã trừ phần sàn báo hoàn nên tỷ lệ Shopee thiên về thấp hơn thực tế.
  - Mã SKU được gộp về mã sản phẩm gốc (MIU88-D → MIU88) để khớp số bán.
- **Tỷ lệ thu hồi** = số lượng đã nhập lại kho ÷ số hàng thực nhận đã kiểm (tốt + hỏng, các hồ sơ đã kiểm trở đi). Ví dụ: nhập lại 3 trên 4 thực nhận → 75%.
- **Thiệt hại (ước tính)** = (hỏng + thiếu) × giá vốn một đơn vị bán (cùng cách tính giá vốn với Bán lẻ, có thử mã gốc nếu mã SKU chưa có giá). Ví dụ: 1 hỏng + 1 thiếu × 30.000 = 60.000 ₫. **Giá trị thu hồi** = số nhập lại × giá vốn (3 × 30.000 = 90.000). Sau bồi thường = thiệt hại − tiền bồi thường đã nhận. Dòng chưa có giá vốn không được tính và được đếm riêng.
- **Đối soát:** “Chưa về quá hạn” khi hồ sơ ở trạng thái dự kiến và (hôm nay − ngày hoàn) **> N** ngày (N = 0: hồ sơ ngày hôm nay chưa tính). Tỷ lệ về kho = đã nhận ÷ dự kiến (không tính kiện ngoài dự kiến). Lệch số lượng chỉ tính hồ sơ đã kiểm.

---

## 4. Dữ liệu

| Bảng | Khóa/ràng buộc chính | Trường đáng chú ý |
|---|---|---|
| `return_conditions` | duy nhất (workspace, `code`) | label, `restockable`, `default_disposition`, `active`, `sort_order`, `version` |
| `return_reasons` | duy nhất (workspace, `code`) | label, `side` (customer/seller/carrier), `active`, `version` |
| `return_cases` | duy nhất (workspace, `number`); **duy nhất (workspace, `tracking_code`) khi mã khác rỗng** | `number` dạng RT-YYYYMMDD-###, tracking_code, order_channel, order_number, carrier, warehouse_id, source (manual/import/orders/scan/expected), status, `unmatched`, reason_id, reason_text, `return_date`, received/inspected/resolved/closed (thời điểm + người), claim_amount/claim_status/claim_paid_amount/claim_evidence/claim_note, note, `version` |
| `return_items` | khóa theo `case_id` (xóa theo hồ sơ) | product_code, variation, qty_expected, qty_received, qty_good, qty_damaged, qty_missing, condition_id, disposition (pending/restock/repair/scrap/supplier/claim), restocked_qty, note |
| `return_events` | chỉ thêm, không sửa | thời điểm, người, action, message, data (JSON) |
| `stock_movements` (dùng chung) | duy nhất (workspace, `ref_key`) | lý do `return_restock` |

- Mọi bảng có `workspace_id` (cách ly dữ liệu giữa workspace).
- **Bất biến:** hồ sơ `closed` / `cancelled`; lịch sử (`return_events`) và audit không bao giờ bị xóa/sửa; không có API xóa hồ sơ, tình trạng hay lý do (chỉ ngừng dùng). Số lượng đã nhập kho không bị rút lại.
- Số hồ sơ đánh theo số đếm trong ngày (tạo thủ công/nhập/quét đều dùng ngày hôm nay).

---

## 5. API (tiền tố `/api/returns`)
Quyền: **Đọc** = owner/admin/manager/accountant/warehouse; **Ghi** = owner/admin/manager/warehouse; **Cấu hình** = owner/admin/manager. Viewer không truy cập được.

| Method | Đường dẫn | Quyền | Mô tả |
|---|---|---|---|
| GET | `/config` | Đọc | Tình trạng, lý do, danh sách hướng xử lý (tự tạo mặc định) |
| POST / PUT | `/config/conditions`, `/config/conditions/{id}` | Cấu hình | Thêm / sửa tình trạng (PUT cần `version`) |
| POST / PUT | `/config/reasons`, `/config/reasons/{id}` | Cấu hình | Thêm / sửa lý do |
| GET | `/cases` | Đọc | Danh sách + lọc (status, q, source, channel, carrier, date_from/to, unmatched, claim_status, order, limit, offset) + đếm theo trạng thái |
| POST | `/cases` | Ghi | Tạo hồ sơ thủ công (409 nếu trùng mã) |
| GET | `/cases/{id}` | Đọc | Chi tiết + lịch sử |
| PUT | `/cases/{id}` | Ghi | Sửa thông tin đầu hồ sơ |
| POST | `/cases/{id}/receive` · `cancel` · `resolve` · `close` · `reopen` | Ghi | Chuyển trạng thái |
| POST / DELETE | `/cases/{id}/items`, `/cases/{id}/items/{item_id}` | Ghi | Thêm / xóa dòng (`version` ở query) |
| GET | `/inspection/queue` | Đọc | Hàng chờ kiểm |
| PUT | `/cases/{id}/inspection` | Ghi | Lưu tiến độ |
| POST | `/cases/{id}/inspection/complete` · `/inspection/reopen` | Ghi | Hoàn tất / mở lại kiểm đếm |
| PUT | `/cases/{id}/dispositions` | Ghi | Đặt hướng xử lý |
| POST | `/cases/{id}/items/{item_id}/restock` | Ghi | Nhập lại kho |
| POST | `/cases/{id}/claim` · `/claim/decision` · `/claim/paid` | Ghi | Khiếu nại ĐVVC |
| POST | `/receiving/scan` | Ghi | Quét nhận kiện |
| GET | `/receiving/pending` · `/receiving/recent` | Đọc | Chờ kiểm + tuổi; lượt quét gần đây |
| POST | `/import/file/preview` · `/import/file/commit` | Ghi | Nhập từ file (multipart) |
| GET | `/import/orders/preview` | Ghi | Xem trước từ đơn hàng |
| POST | `/import/orders/commit` | Ghi | Tạo hồ sơ từ đơn hàng (có thể chọn `keys`) |
| GET | `/reports/overview` | Đọc | Báo cáo (cần date_from/date_to, tối đa 400 ngày) |
| GET | `/reconcile` | Đọc | Đối soát (`overdue_days` 0–120, `include_cancelled_orders`) |
| GET | `/summary` | Đọc | Bộ đếm hiện tại |

Lỗi chung: 401 chưa đăng nhập; 403 “Tài khoản không có quyền thực hiện thao tác này.”; 404 hồ sơ không thuộc workspace; 409 xung đột phiên bản/trạng thái; 422 dữ liệu sai (`{message, errors[]}`).

---

## 6. Phân quyền theo vai trò

| Vai trò | Xem (báo cáo, danh sách) | Thao tác (quét, kiểm, nhập kho, khiếu nại, nhập dữ liệu) | Cấu hình tình trạng/lý do |
|---|---|---|---|
| owner / admin | Có | Có | Có |
| manager | Có | Có | Có |
| warehouse | Có | Có | Chỉ xem |
| accountant | Có | Không (403) | Chỉ xem |
| viewer | Không (403) | Không | Không |

(Đã có test cho các nhóm: đọc/ghi từng vai trò, cấu hình, nhập file.)

---

## 7. Liên kết với phân hệ khác

**Đọc:**
- Module **Đơn hàng** (`services/orders.collect`) và các dòng nhập TikTok/Shopee (`FactRow`) để tạo hồ sơ dự kiến và liệt kê “đơn hoàn chưa có hồ sơ”.
- **Sổ bán chung** (`units_sold_by_day_code`) làm mẫu số tỷ lệ hoàn.
- **Tài chính** (cách tính giá vốn như Bán lẻ, `resolve_line`) cho giá trị ước tính.
- **Master Data**: danh sách kho, sản phẩm/SKU (gộp mã).

**Ghi:** `StockMovement` (lý do `return_restock`) vào sổ kho chung khi nhập lại kho; audit log (`returns.*`).

**Không ghi sang Tài chính/P&L.** Hàng hoàn chưa tự điều chỉnh doanh thu hay giá vốn (chưa làm).

**Cung cấp cho BI** (`services/returns_kpis.py`, phòng ban “Hàng hoàn”, module `returns`; đơn vị `pct` là điểm phần trăm 0–100):

| KPI | Đơn vị | Hướng tốt |
|---|---|---|
| Tỷ lệ hoàn | % | giảm |
| Hồ sơ hoàn đang mở (dự kiến/đã nhận/đang kiểm/đã kiểm — thời điểm hiện tại) | số | giảm |
| Kiện đã nhận chưa kiểm | số | giảm |
| Số ngày TB từ nhận đến kiểm xong (kiện kiểm xong trong kỳ) | ngày | giảm |
| Tỷ lệ thu hồi nhập lại kho | % | tăng |
| Giá trị khiếu nại ĐVVC đang mở | VND | giảm |

| Cảnh báo (mã) | Điều kiện |
|---|---|
| `returns-overdue` | Hồ sơ dự kiến quá **7 ngày** chưa về (danger nếu lâu nhất > 30 ngày, ngược lại warning) |
| `returns-inspection-backlog` | Kiện đã nhận ≥ **2 ngày** chưa kiểm xong (danger nếu lâu nhất ≥ 7 ngày hoặc ≥ 20 kiện) |
| `returns-rate-high` | Tỷ lệ hoàn > **15%** và đã bán ≥ **10** sản phẩm (danger nếu > 30%) |
| `returns-unclaimed-damage` | Hồ sơ đã kiểm có hàng hỏng/thiếu, lý do thuộc ĐVVC hoặc chưa chọn lý do, chưa khiếu nại |

---

## 8. Kiểm thử
Chạy trên PostgreSQL thật: **69 test** của phân hệ (53 test API trong `test_returns.py` + 16 test hàm thuần trong `test_returns_engine.py`), tất cả đạt; toàn bộ bộ test của backend (384 test, kể cả phân hệ khác) đạt ở lần chạy cuối trước khi dọn 2 import thừa; sau đó chạy lại 69 test này vẫn đạt.

Bao phủ chính:
- Cấu hình: dữ liệu mặc định chỉ tạo một lần, quyền, trùng mã, hướng mặc định không hợp lệ, xung đột phiên bản, tình trạng ngừng dùng không chọn được.
- Hồ sơ: đánh số RT-…, trùng mã, luồng đầy đủ kèm lịch sử, mọi chuyển trạng thái trái phép, hủy phải có lý do, quét hồ sơ đã hủy, xung đột phiên bản, thêm/xóa dòng, mở lại kiểm đếm/hồ sơ, hồ sơ đóng bất biến.
- Kiểm đếm: bất biến tốt+hỏng+thiếu, số âm, dòng không thuộc hồ sơ, thiếu tình trạng, không có dòng, kiện thất lạc, hướng mặc định.
- Nhập kho: ghi sổ kho đúng tham chiếu, không vượt số tốt, nhập từng phần, không cộng đôi, khóa idempotency, tình trạng không cho phép, kho hợp lệ.
- Khiếu nại: toàn bộ chuỗi, chặn đóng khi chưa kết thúc, gửi lại sau khi bị từ chối.
- Nhận kiện: khớp, trùng, ngoài dự kiến, theo mã đơn, tuổi kiện, hàng chờ.
- Nhập file/đơn: xem trước không ghi, idempotent, bổ sung dòng, CSV dấu `;`, tiêu đề linh hoạt, file hỏng, quyền, kỳ không hợp lệ.
- Báo cáo & đối soát: các con số tính tay (mục 3.8), KPI và cảnh báo, không lỗi khi dữ liệu rỗng.
- Phân quyền theo vai trò và cách ly workspace (không xem/sửa/dùng id của workspace khác).

Giao diện: kiểm tay một phần trên trình duyệt (xem mục 10); không có test tự động cho giao diện.

---

## 9. Giả định & quyết định cần chủ sản phẩm duyệt
1. **Ý nghĩa “Thực nhận”**: là số lượng ghi nhận trên dòng, phải = tốt + hỏng + thiếu (theo yêu cầu). Chênh lệch tính trên (tốt + hỏng). Kiện thất lạc ghi thực nhận = thiếu = N.
2. **Một tình trạng cho mỗi dòng**; muốn xử lý hàng tốt và hàng hỏng khác nhau phải tách thành hai dòng cùng SP.
3. “Thiếu hàng” được cấu hình là **được nhập kho** (hàng có mặt còn tốt vẫn nhập); “Sai hàng” mặc định chưa quyết định; “Mất kiện” mặc định khiếu nại ĐVVC. Đổi được ở màn Cấu hình.
4. Dòng chọn “Nhập lại kho” phải nhập **đủ** hàng tốt mới được đánh dấu đã xử lý.
5. Hướng Sửa chữa / Tiêu hủy / Trả NCC **không** tạo biến động kho.
6. Không thể hủy hồ sơ sau khi đã kiểm; muốn sửa sau khi kiểm dùng “Mở lại kiểm đếm”/“Mở lại để chỉnh sửa” (thêm ngoài yêu cầu).
7. Đóng hồ sơ bị chặn khi khiếu nại còn chờ duyệt/chờ bồi thường.
8. **Mẫu số tỷ lệ hoàn** là số bán của sổ chung; với Shopee đã trừ phần sàn báo hoàn nên tỷ lệ thấp hơn thực tế. Đơn “hủy” cũng được tính vào tử số nếu đã tạo hồ sơ.
9. Đơn **hủy** chỉ nên đưa vào khi hàng đã giao đi và quay về (mặc định chỉ lấy đơn “Hoàn/trả”).
10. Ngưỡng cảnh báo (7 ngày quá hạn, 2 ngày tồn kiểm, 15% tỷ lệ hoàn, tối thiểu 10 SP bán) là hằng số trong mã, chưa cấu hình được trên giao diện.
11. Bằng chứng khiếu nại chỉ là ghi chú văn bản.
12. Một mã vận đơn chỉ thuộc một hồ sơ; nhiều đơn cùng một vận đơn chưa hỗ trợ.

---

## 10. Giới hạn, chưa làm, chưa kiểm chứng
**Chưa làm:** kết nối API sàn/ĐVVC; tải ảnh/tệp bằng chứng; xuất Excel/CSV báo cáo; hạch toán doanh thu/giá vốn hoàn sang Tài chính; ngưỡng cảnh báo chỉnh được; xóa hồ sơ; tách một hồ sơ nhiều vận đơn; kiểm đếm theo vị trí kệ (chỉ có chọn kho).

**Hạn chế đã biết:**
- Nếu không chọn kho khi quét/nhập kho, biến động kho được ghi **không gắn kho** (không hiện trong tồn theo từng kho).
- Số dòng lỗi trong file đếm theo thứ tự dòng sau khi bỏ dòng trống, có thể lệch với số dòng Excel.
- Chỉnh “Mã đơn hàng” của hồ sơ bằng API không kiểm tra trùng (chỉ mã vận đơn được kiểm).
- Trên giao diện Hậu mãi, nút gửi khiếu nại chỉ hiện khi hồ sơ đã nhận trở đi; API còn cho phép gửi khi hồ sơ ở trạng thái “dự kiến” (ví dụ kiện thất lạc chưa về).
- Số hồ sơ RT-… đánh theo số đếm; tạo song song cùng lúc có thể trùng số (chỉ có thử lại ở thao tác quét).
- Bảng theo mã sản phẩm: cột “Hồ sơ” ở API thực chất đếm số dòng hàng.

**Chưa kiểm chứng:**
- Tên cột thật của file xuất Shopee/TikTok (Mã vận đơn, Lý do trả hàng…) – đã đoán theo tên thông dụng, có test bằng dữ liệu giả.
- Tải file Excel/CSV thật trên giao diện trình duyệt (đã có test API; trang hiển thị bình thường).
- Quét đồng thời từ hai máy (chỉ test đường “quét trùng”).
- Tiếng bíp, chế độ tối, đọc màn hình.
- Giao diện đã kiểm tay: Báo cáo, Nhận kiện (khớp + quét trùng), Trạm kiểm đếm (mở phiếu, “Đủ, tốt”, hoàn tất), Hậu mãi (nhập kho, đánh dấu đã xử lý), Đối soát, Nhập dữ liệu và Cấu hình hiển thị đúng, không tràn ngang ở 375px. Chưa bấm thử trên giao diện: gửi/duyệt/bồi thường khiếu nại, đóng hồ sơ, sửa cấu hình, hủy hồ sơ.

---

## 11. Kịch bản test thủ công với dữ liệu demo

**Chuẩn bị:** chạy backend `:8000` + frontend `http://localhost:5173`, rồi: `cd backend && uv run python scripts/seed_demo.py && uv run python scripts/seed_returns.py` (chạy lại seed an toàn, không tạo trùng). Đăng nhập `demo@example.com` / `demo-pass-123` (vai trò owner), vào menu **Hàng hoàn / Reverse Ops**. Chọn kỳ trên cùng là **tháng hiện tại**.

**Dữ liệu seed (ngày tính lùi từ hôm nay; trạng thái sau khi chạy seed trên DB mới):**

| Mã vận đơn | Mã đơn | SP | SL | Trạng thái sau seed |
|---|---|---|---|---|
| DEMO-R001 | SP-D001 | MIU88 | 2 | Đã đóng (đã nhập kho 2) |
| DEMO-R002 | TT-D002 | MIU86 | 1 | Đã xử lý (đã nhập kho 1) |
| DEMO-R003 | SP-D003 | MIU99 | 3 | Đã kiểm: hỏng 3, tình trạng Lỗi nhẹ, hướng mặc định Sửa chữa |
| DEMO-R004 | SP-D004 | MIU88 | 1 | Đã xử lý, hỏng 1 (Tiêu hủy), khiếu nại 129.000 ₫ **đã gửi** (Đang khiếu nại) |
| DEMO-R005 | TT-D005 | MIU25-SET | 1 | Đang kiểm (đã lưu tiến độ) |
| DEMO-R006, R007 | SP-D006, TT-D007 | MIU88, MIU68-COC | 2, 1 | Đã nhận, chưa kiểm |
| DEMO-R008 | SP-D008 | MIU86 | 1 | Dự kiến, quá hạn (hoàn 15 ngày trước) |
| DEMO-R009 | TT-D009 | MIU99 | 2 | Dự kiến, quá hạn (11 ngày trước) |
| DEMO-R010 | SP-D010 | MIU88 | 1 | Dự kiến (2 ngày trước) |
| DEMO-R011 | SP-D011 | MIU25-AO | 2 | Đã kiểm: tốt 1, thiếu 1 (Thiếu hàng), đã nhập kho 1 |
| DEMO-STRAY-1 | – | – | – | Đã nhận, ngoài dự kiến (đỏ “Không khớp”) |

(Nếu ngày hôm nay là đầu tháng, một số ngày hoàn rơi vào tháng trước và không hiện trong kỳ tháng này – chọn kỳ rộng hơn.)

### A. Báo cáo
1. Vào **Báo cáo & tỷ lệ hoàn**. Kỳ = tháng này. **Mong đợi:** các thẻ có số; tỷ lệ hoàn là một số dương (ví dụ khoảng 8,7% trong lần chạy thử, tùy ngày chạy); có biểu đồ tuần; dải nhãn “… kiện chờ kiểm”, “Khiếu nại đang mở 129.000 ₫”.
2. Đổi kỳ (thanh trên cùng) sang một tháng không có dữ liệu. **Mong đợi:** thẻ về 0, tỷ lệ hoàn “—” (không lỗi chia 0), bảng ghi “Chưa có dữ liệu”.

### B. Nhận kiện
3. Vào **Nhận kiện chưa kiểm**. Gõ `demo-r010` (chữ thường) → Enter. **Mong đợi:** khung xanh “ĐÃ NHẬN – KHỚP HỒ SƠ”, ô nhập trống và còn focus; “Chờ kiểm” tăng 1.
4. Quét lại `DEMO-R010`. **Mong đợi:** khung vàng “ĐÃ QUÉT TRƯỚC ĐÓ”, trạng thái hồ sơ không đổi.
5. Quét `ABC-NOPE-1`. **Mong đợi:** khung xanh dương “KIỆN NGOÀI DỰ KIẾN – ĐÃ GHI NHẬN”, hồ sơ mới có nhãn “Không khớp”. Quét lại cùng mã → “ĐÃ QUÉT TRƯỚC ĐÓ” (không tạo thêm hồ sơ).
6. Gõ vài khoảng trắng rồi Enter. **Mong đợi:** nút Nhận kiện bị khóa (không gửi). *(Âm tính)*
7. Quét `SP-D008` (mã đơn, không phải vận đơn). **Mong đợi:** khớp hồ sơ DEMO-R008 và chuyển “Đã nhận”.

### C. Kiểm đếm
8. Vào **Trạm kiểm đếm**, gõ `DEMO-R010` → Enter. **Mong đợi:** mở phiếu RT-… với dòng MIU88 dự kiến 1.
9. Đặt **Thực nhận 3, Tốt 1, Hỏng 1, Thiếu 0** và chọn tình trạng “Hư hỏng”. **Mong đợi:** dòng tô hồng “Tốt + hỏng + thiếu = 2 ≠ thực nhận 3”. Bấm **Hoàn tất kiểm đếm**. **Mong đợi:** lỗi đỏ “Chưa thể hoàn tất kiểm đếm. Dòng MIU88 / Xám: tốt (1) + hỏng (1) + thiếu (0) = 2, phải bằng số thực nhận (3).”; hồ sơ không đổi trạng thái. *(Âm tính)*
10. Sửa thành **Thực nhận 1, Tốt 1, Hỏng 0, Thiếu 0**, tình trạng “Nguyên vẹn” (hoặc bấm **Đủ, tốt**). Bấm **Lưu tiến độ** → thông báo “Đã lưu tiến độ…”, hồ sơ “Đang kiểm”. Bấm **Hoàn tất kiểm đếm** → “Đã hoàn tất kiểm đếm…”, trạng thái “Đã kiểm”, có nút **Mở lại kiểm đếm**.
11. Bỏ chọn tình trạng ở một phiếu khác (ví dụ DEMO-R006: Thực nhận 2, Tốt 2, không chọn tình trạng) rồi **Hoàn tất**. **Mong đợi:** “Dòng …: chưa chọn tình trạng hàng.” *(Âm tính)*
12. Mở phiếu DEMO-STRAY-1 (kiện lạ): chưa có dòng nào. Bấm **Hoàn tất kiểm đếm** → “Kiện chưa có dòng hàng nào để kiểm…”. Bấm **Thêm / tách dòng**, nhập `MIU88` → dòng mới (dự kiến 0, có biểu tượng thùng rác). Đặt thực nhận 1 / tốt 1, tình trạng “Sai hàng” (hướng mặc định là chưa quyết định) rồi **Hoàn tất kiểm đếm**.

### D. Hậu mãi
13. Vào **Xử lý hậu mãi** → tab **Chờ xử lý**, mở hồ sơ DEMO-R010 (hoặc DEMO-R003). **Mong đợi (R010):** hướng xử lý đã tự đề xuất “Nhập lại kho”, cột nhập kho “0/1”.
14. Bấm **Nhập kho** (để trống số lượng). **Mong đợi:** “Đã nhập lại kho…”, cột “1/1”, lịch sử có “Nhập lại kho 1 × MIU88.”. Kiểm tra tồn: menu Quản lý sản xuất → Tồn kho: MIU88 tăng 1 (chưa kiểm chứng đường điều hướng cụ thể trên giao diện).
15. Hồ sơ DEMO-R003 (Hư hỏng/Lỗi nhẹ): mở danh sách chọn **Hướng xử lý**. **Mong đợi:** *không có* lựa chọn “Nhập lại kho” (tình trạng không cho phép). Chọn “Tiêu hủy” → thông báo “Đã cập nhật hướng xử lý.”
16. Trên DEMO-R011 (đã nhập 1/1 hàng tốt): hướng đã khóa (chỉ hiện nhãn, không đổi được vì đã nhập kho). Bấm **Đánh dấu đã xử lý** → “Đã đánh dấu xử lý xong.”
17. Hồ sơ DEMO-R003 sau khi chọn hướng: bấm **Đánh dấu đã xử lý** → thành công. Hồ sơ nào còn dòng “Chưa quyết định” → lỗi “Chưa thể đánh dấu đã xử lý. Dòng …: chưa chọn hướng xử lý.” *(Âm tính – dùng hồ sơ DEMO-STRAY-1 đã hoàn tất ở bước 12, hướng còn “Chưa quyết định”)*
18. Hồ sơ DEMO-R004 (khiếu nại đã gửi): tab **Đang khiếu nại** → mở. Hồ sơ đang ở trạng thái “Đã xử lý” nên có nút **Đóng hồ sơ** → bấm, rồi xác nhận trong hộp thoại. **Mong đợi:** lỗi “Khiếu nại đơn vị vận chuyển chưa kết thúc… Hoàn tất khiếu nại trước khi đóng hồ sơ.” *(Âm tính)*
19. Cùng hồ sơ: bấm **Được chấp nhận** (ghi chú tùy ý) → trạng thái “Được chấp nhận”, hồ sơ chuyển sang tab **Chờ bồi thường**. Nhập số tiền 100000 → **Ghi nhận đã bồi thường** → “Đã được bồi thường 100.000 ₫”. Bấm **Đóng hồ sơ** → hộp xác nhận nêu “không thể sửa nữa” → xác nhận → “Đã đóng hồ sơ.”; hồ sơ nằm ở tab **Đã đóng**, mọi nút ghi biến mất.
20. Hồ sơ đã kiểm bất kỳ chưa khiếu nại (DEMO-R003): để trống số tiền, bấm **Gửi khiếu nại** (nút bị khóa khi chưa nhập số tiền và lý do). Nhập số tiền 50000 + lý do “Hộp rách” → gửi → “Đã gửi khiếu nại”. Thử gửi lại → khung nhập biến mất (đã ở trạng thái “Đã gửi”).

### E. Đối soát
21. Vào **Đối soát giao hoàn**. **Mong đợi:** “Chưa về > 7 ngày” liệt kê DEMO-R008 (15 ngày) và DEMO-R009 (11 ngày) — nếu bước 7 đã nhận R008 thì chỉ còn R009; “Nhận ngoài dự kiến” có DEMO-STRAY-1 (và ABC-NOPE-1 nếu đã làm bước 5); “Lệch số lượng” có DEMO-R011 (dự kiến 2, thực nhận 1, chênh −1, thiếu 1).
22. Đổi “Quá hạn sau” thành 12. **Mong đợi:** chỉ còn hồ sơ quá 12 ngày (R008 nếu chưa nhận). Đổi thành 30 → danh sách trống (“Không có kiện nào quá hạn.”).

### F. Nhập dữ liệu
23. Tạo file Excel `hoan.xlsx` với tiêu đề: `Mã vận đơn | Mã đơn hàng | Kênh | Lý do hoàn | SKU | Số lượng | Ngày hoàn` và các dòng: `TEST001 | O1 | Shopee | Sai size | MIU25 | 2 | <ngày hôm nay>`; `TEST002 | O2 | TikTok Shop | Khách đổi ý | MIU88 | 1 | <hôm nay>`; `| | Shopee | | MIU1 | 1 |` (không có mã); `TEST003 | O3 | Shopee | | MIU9 | abc |`.
24. Vào **Nhập dữ liệu hoàn / hủy**, chọn file → **Xem trước**. **Mong đợi:** “2 hồ sơ mới”, 3 sản phẩm, “2 dòng bị bỏ qua vì lỗi” (Thiếu cả mã vận đơn và mã đơn hàng; Số lượng không hợp lệ: abc). Kiểm tra ở màn “Nhận kiện”/danh sách: chưa có hồ sơ TEST nào (xem trước không ghi).
25. Bấm **Tạo hồ sơ hoàn dự kiến**. **Mong đợi:** “Đã tạo 2 hồ sơ mới, bổ sung 0 dòng hàng, bỏ qua 0 hồ sơ đã có.” Xem trước và ghi **lại cùng file** → “0 hồ sơ mới … 2 đã có, bỏ qua”; nút tạo bị khóa. *(Chống trùng)*
26. Thử tải file `.pdf` hoặc file không có dòng tiêu đề đúng. **Mong đợi:** lỗi đỏ “Chỉ hỗ trợ file .xlsx hoặc .csv.” hoặc “Không tìm thấy dòng tiêu đề có cột Mã vận đơn hoặc Mã đơn hàng.” *(Âm tính)*
27. Khối 2 (từ đơn hàng): chọn kênh, **Xem trước**. Dữ liệu seed demo không có đơn nào ở trạng thái hoàn → **Mong đợi:** “Không có đơn hoàn / hủy nào trong kỳ và kênh đã chọn.” (đường tạo từ đơn chỉ được kiểm bằng test tự động, chưa có dữ liệu demo cho nó).

### G. Cấu hình và phân quyền
28. Vào **Cấu hình tình trạng** → **Thêm tình trạng**: tên “Trả nhà cung cấp”, tích “được nhập lại kho” = bỏ trống, hướng mặc định “Trả nhà cung cấp” → **Lưu**. **Mong đợi:** thêm dòng mới (mã `tra_nha_cung_cap`). Thêm lại cùng tên → lỗi “Mã tình trạng “tra_nha_cung_cap” đã tồn tại.” *(Âm tính)*
29. Sửa tình trạng bất kỳ: chọn hướng mặc định “Nhập lại kho” nhưng **bỏ** tích “được nhập lại kho” — giao diện tự đổi hướng về “Chưa quyết định” (đúng; nếu gọi API trực tiếp sẽ nhận 422).
30. Đăng xuất. Dùng Master Data → tài khoản & vai trò để tạo (hoặc dùng sẵn) người dùng **accountant**, đăng nhập: vào được các màn hình, thấy thông báo “Bạn chỉ có quyền xem…”, không có nút quét/lưu/nhập kho; trang Cấu hình báo chỉ Quản lý trở lên được chỉnh. Người dùng **viewer**: menu Hàng hoàn không dùng được (403). Người dùng **warehouse**: thao tác được nhưng không thấy nút Thêm/Sửa ở Cấu hình. *(Chưa kiểm chứng hết trên giao diện; quyền ở API đã có test.)*
31. Xung đột phiên bản (cần 2 trình duyệt): mở cùng một hồ sơ ở 2 tab, ở tab 1 bấm **Lưu tiến độ**, ở tab 2 (chưa tải lại) bấm **Lưu tiến độ**. **Mong đợi:** thông báo “Hồ sơ vừa được người khác cập nhật. Hãy tải lại rồi thao tác tiếp.” (chưa kiểm chứng trên giao diện; API có test).
