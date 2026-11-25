# Báo cáo phân hệ: Quản lý sản xuất (Production)

Phạm vi tài liệu: backend (`backend/app/...production*`), frontend (`frontend/src/pages/production/*`), test (`backend/tests/test_production*.py`), seed (`backend/scripts/seed_production.py`).
Ký hiệu: **[Đã test]** = có test tự động; **[Đã xem trên trình duyệt]** = agent đã chạy thử giao diện; **[Chưa kiểm chứng]** = chưa có test hay chạy thử.

---

## 1. Mục tiêu & phạm vi

Luồng nghiệp vụ (đáy sơ đồ): *Bán hàng + Tồn kho + Dự báo → Quản lý sản xuất → Nhập hàng về kho → Cập nhật tồn kho & giá vốn*.
Nhà cung cấp/xưởng là **Đối tác loại NCC** ở Dữ liệu gốc; sản phẩm là **Sản phẩm** ở Dữ liệu gốc. Sổ kho là bảng dùng chung `stock_movements` (tồn = tổng các dòng).

| Mục sơ đồ | Đã làm | Màn hình (menu) |
|---|---|---|
| Dự kiến sản xuất | Tính tồn, hàng đang về, tốc độ bán, số ngày tồn, điểm đặt hàng, số lượng gợi ý, trạng thái; giải thích từng số; "Tạo lệnh từ gợi ý" | Dự kiến sản xuất |
| Gói lệnh sản xuất | Lệnh Nháp → Phát hành → Đang SX → Nhận hàng → Đóng/Hủy; sửa, điều chỉnh hạn giao, lịch sử lệnh | Lệnh sản xuất |
| Nhập hàng về | Phiếu nhập theo lệnh (hoặc không theo lệnh), dung sai, hủy phiếu bằng bút toán đảo, ghi sổ kho; gợi ý giá vốn | Nhập hàng về |
| Nhập hàng tự động | Danh sách dưới điểm đặt hàng, "chạy kiểm tra" tạo lệnh Nháp, nhật ký lần chạy | Nhập hàng tự động |
| Lịch sử & giao nhận | Tỷ lệ đúng hạn, trễ trung bình, tỷ lệ đáp ứng, bảng điểm NCC, lệnh quá hạn, dòng thời gian | Lịch sử & giao nhận |
| Phân tích bán hàng | Số bán theo ngày/tuần, kênh, ABC, tốc độ 7/14/30 ngày, xu hướng, sell-through | Phân tích bán hàng |
| Thiết lập sản phẩm | Thông số theo sản phẩm, tham số chung, xuất/nhập CSV | Thiết lập sản phẩm & dữ liệu |
| Cấu hình & dữ liệu | (gộp chung màn hình trên) | như trên |
| (bổ sung) Tồn kho | Giao diện trên sổ kho dùng chung: tồn, sổ kho, điều chỉnh, đồng bộ xuất bán | Tồn kho |

**KHÔNG làm** (xem thêm mục 10): tiến trình chạy nền tự động; kết nối API TikTok/Shopee; ghi giá vốn vào Tài chính; công thức/BOM nguyên vật liệu; kế hoạch năng lực xưởng; thanh toán công nợ NCC; in/xuất PDF lệnh; gửi lệnh cho NCC qua email/Zalo; chuyển kho.

---

## 2. Màn hình & chức năng

Tất cả màn hình dùng kỳ (từ–đến) ở thanh trên cùng khi cần (Phân tích, Lịch sử, Đồng bộ xuất bán). Người không có quyền ghi chỉ thấy thông báo "Bạn chỉ có quyền xem…" và không thấy nút ghi.

### 2.1 Dự kiến sản xuất (`/production`) [Đã xem trên trình duyệt]
- 4 ô tổng hợp: Nguy cơ hết hàng / Sắp hết / Tồn dư / Cần sản xuất.
- Bộ lọc: **Tốc độ bán tính theo** (Pha trộn 7/14/30, 7, 14, 30 ngày), **Trạng thái**, ô tìm mã/tên.
- Bảng: Tồn kho, Đang về, Nháp, Bán/ngày, Xu hướng (7 ngày so với 7 ngày trước; "mới" nếu kỳ trước = 0), Ngày tồn, Điểm đặt hàng, Gợi ý SX (kèm giá trị dự kiến nếu có giá vốn dự kiến), Trạng thái.
- Bấm mã sản phẩm → mở **cách tính** (từng bước với số thật) và thông số đầu vào.
- Nút **"Chọn các mục cần sản xuất"** (chọn sản phẩm có gợi ý sau khi trừ lệnh Nháp > 0 và không phải Tồn dư), **"Tạo lệnh từ gợi ý (n)"** → hộp xác nhận liệt kê sản phẩm; kết quả: mỗi NCC mặc định một lệnh **Nháp** (sản phẩm chưa có NCC vào một lệnh riêng). Sản phẩm đã có Nháp bao phủ nhu cầu hiện nhãn "không cần" và bị bỏ qua.
- Ghi chú cuối trang nêu rõ: tồn kho chỉ giảm sau khi "Đồng bộ xuất bán"; lệnh Nháp chưa tính là hàng đang về; nguồn số liệu bán.

### 2.2 Lệnh sản xuất (`/production/orders`) [Đã xem trên trình duyệt: danh sách, mở form tạo]
- Ô tổng hợp: lệnh đang mở, giá trị còn phải nhận, quá hạn, nháp (tính trên danh sách đang lọc).
- Lọc: trạng thái, tìm số lệnh/NCC/mã sản phẩm, "Chỉ lệnh quá hạn".
- Mỗi dòng: Xem (chi tiết + phiếu nhập + lịch sử lệnh), Sửa/Xóa (chỉ Nháp), Điều chỉnh hạn giao & ghi chú (lệnh đang mở), **Nhập hàng** (chuyển sang trang Nhập hàng về với lệnh đã chọn), nút đổi trạng thái (Phát hành / Bắt đầu sản xuất / Đóng lệnh / Hủy) — mỗi nút có hộp xác nhận giải thích hậu quả; Hủy yêu cầu nhập lý do (không bắt buộc ở server).
- Form tạo/sửa: NCC, kho, ngày bắt đầu, hạn giao, ghi chú, các dòng (mã SP, phân loại, số lượng, đơn giá thỏa thuận, ghi chú), tổng giá trị. Lỗi hiện ngay trong form.

### 2.3 Nhập hàng về (`/production/receipts`) [Đã xem trên trình duyệt: quét mã và ghi nhận]
- Chọn lệnh đang chờ hàng (Đã phát hành / Đang SX / Nhận một phần). Bảng dòng: Đặt, Đã nhận, Còn lại, **Nhận lần này**, **Lỗi (không nhập)**, Ghi chú.
- Kiểu bàn phím: ô "Quét/nhập mã sản phẩm" tự focus; gõ mã + Enter = +1 cho dòng đó (bíp thành công/thất bại), ô được xóa và focus lại; **Enter trống = ghi nhận phiếu**. Vẫn có thể gõ số vào từng ô.
- Dòng vượt số đặt (trong dung sai) tô vàng và bắt buộc ghi chú; vượt dung sai tô đỏ. Phản hồi to màu xanh/đỏ + danh sách "Vừa ghi nhận".
- Mỗi lần mở form có một `client_key` ngẫu nhiên: bấm đúp không tạo hai phiếu.
- "Lịch sử phiếu nhập" (100 phiếu gần nhất) với nút **Hủy phiếu** (cần lý do ≥ 3 ký tự).
- **"Cập nhật giá vốn: gợi ý từ giá nhập"**: bảng giá nhập bình quân, giá nhập gần nhất, giá vốn Tài chính, chênh lệch; link tới Tài chính > Giá vốn. Chỉ là gợi ý.

### 2.4 Nhập hàng tự động (`/production/auto`) [Đã xem trên trình duyệt]
- Giải thích: không có tiến trình nền; chỉ chạy khi bấm; chỉ tạo Nháp; chạy lại không tạo trùng.
- Bảng sản phẩm ở trạng thái Sắp hết / Nguy cơ hết hàng có gợi ý > 0, kèm nhãn "Tự động" (cờ), "Đã có lệnh bao phủ".
- Nút **"Chạy kiểm tra cho mục đã chọn"** và **"Chạy theo cờ tự động"** → hộp xác nhận → kết quả (lệnh tạo, sản phẩm bỏ qua + lý do).
- **Nhật ký các lần chạy**: thời điểm, số ứng viên, lệnh đã tạo, lý do bỏ qua.

### 2.5 Lịch sử & giao nhận (`/production/history`) [Đã xem trên trình duyệt]
Theo kỳ trên thanh trên cùng: 4 ô (Giao đúng hạn, Trễ trung bình, Tỷ lệ đáp ứng, Lệnh quá hạn), danh sách lệnh quá hạn (tính theo hôm nay), bảng điểm từng NCC, dòng thời gian (tạo lệnh, đổi trạng thái, điều chỉnh, phiếu nhập, hủy phiếu).

### 2.6 Phân tích bán hàng (`/production/analysis`) [Đã xem trên trình duyệt]
Ô tổng hợp (tổng đã bán, số SP có bán, nhóm A, B/C), biểu đồ đường theo ngày/tuần, biểu đồ tròn cơ cấu kênh, biểu đồ cột top 10 sản phẩm, bảng chi tiết (ABC, đã bán, tỷ trọng, tốc độ 7/14/30 ngày, xu hướng, kênh, tồn, sell-through). Có chú thích nguồn số liệu và cách tính.

### 2.7 Tồn kho (`/production/stock`) [Đã xem trên trình duyệt: bố cục]
- Tồn hiện tại (lọc kho, tìm kiếm, "chỉ tồn ≤ 0 hoặc chưa có trong Dữ liệu gốc"), số âm tô đỏ.
- Sổ kho 200 dòng gần nhất, lọc theo mã, lý do, từ/đến ngày.
- **Điều chỉnh tồn** (mã, số lượng +/−, loại, kho, **lý do bắt buộc**).
- **Đồng bộ xuất bán từ đơn hàng**: hộp giải thích rồi ghi dòng xuất kho cho kỳ đang chọn (cắt đến hôm nay). Chạy lại không trừ đôi (mỗi ngày trong kỳ được thay bằng số liệu mới nhất).

### 2.8 Thiết lập sản phẩm & dữ liệu (`/production/config`) [Đã xem trên trình duyệt: bố cục]
- **Tham số chung**: dung sai nhận hàng vượt (%), cách tính tốc độ bán mặc định (lưu được; xem mục 9 về việc tham số "mặc định" chưa được trang Dự kiến dùng làm giá trị khởi tạo).
- Bảng thông số từng sản phẩm; Sửa (hộp thoại có kiểm tra khoảng giá trị), Đặt lại mặc định.
- **Xuất CSV**, **Nhập CSV/XLSX**: chọn file → Xem trước (số dòng hợp lệ/lỗi, tạo mới/cập nhật) → Lưu (từ chối toàn bộ nếu còn dòng lỗi).

---

## 3. Logic nghiệp vụ

### 3.1 Giá trị mặc định & khoảng hợp lệ của thiết lập sản phẩm [Đã test]
| Trường | Mặc định | Khoảng |
|---|---|---|
| Thời gian sản xuất (ngày) | 14 | 0–365 |
| Tồn an toàn | 0 | 0–1.000.000 |
| Số ngày tồn mục tiêu | 30 | 0–365 |
| MOQ | 1 | 1–1.000.000 |
| Bội số lô | 1 | 1–1.000.000 |
| Giá vốn dự kiến | (trống) | 0–100.000.000 |
Nhà cung cấp mặc định phải là đối tác loại NCC của workspace. Lỗi: *"Thiết lập không hợp lệ."* + từng dòng, ví dụ *"Thời gian sản xuất (ngày) phải là số nguyên từ 0 đến 365."*; NCC sai: *"Đối tác được chọn không phải nhà cung cấp (NCC) trong Dữ liệu gốc."*

### 3.2 Tốc độ bán, ngày tồn, điểm đặt hàng, gợi ý [Đã test, tính tay]
- Tốc độ cửa sổ N = số đơn vị bán trong N ngày kết thúc **hôm nay** (hoặc `as_of`) ÷ N. Pha trộn = 0,5·v7 + 0,3·v14 + 0,2·v30.
- Ngày tồn = (tồn + đang về) ÷ tốc độ; bằng 0 tốc độ → để trống.
- Điểm đặt hàng = làm tròn lên (tốc độ × thời gian SX + tồn an toàn).
- Nhu cầu = tốc độ × (thời gian SX + ngày tồn mục tiêu) − tồn − đang về. Gợi ý = 0 nếu nhu cầu ≤ 0 hoặc tốc độ = 0; ngược lại làm tròn **lên** theo bội số lô, rồi không thấp hơn MOQ (MOQ cũng làm tròn lên theo lô).
- **Ví dụ 1:** tốc độ 2,0; SX 14 ngày; tồn mục tiêu 30; tồn 40; đang về 10; tồn an toàn 20; MOQ 50; lô 10. Ngày tồn = 50 ÷ 2 = 25. Điểm đặt = 2×14+20 = 48. Nhu cầu = 2×44 − 50 = 38 → lô 10 → 40 → nâng lên MOQ → **50**. (Vị thế 50 > 48 nên trạng thái "Ổn định" dù vẫn có gợi ý.)
- **Ví dụ 2 (pha trộn):** v7=30, v14=15, v30=7 → 0,5×30+0,3×15+0,2×7 = **20,9**. Với cửa sổ 7 ngày, SX 10, an toàn 50, mục tiêu 20, tồn 200, MOQ 100, lô 50: điểm đặt = 30×10+50 = 350; nhu cầu = 30×30−200 = 700 → gợi ý **700**; vị thế 200 < 30×10=300 → "Nguy cơ hết hàng". Với cửa sổ 30 ngày: nhu cầu 7×30−200 = 10 → lô 50 → MOQ 100 → **100**.
- **Trạng thái:** *Nguy cơ hết hàng* nếu có bán và (tồn+đang về ≤ 0 hoặc < tốc độ × thời gian SX); *Sắp hết* nếu ≤ tốc độ×SX + tồn an toàn; *Tồn dư* nếu số ngày tồn > 2 × (thời gian SX + ngày tồn mục tiêu); còn lại *Ổn định*. Tốc độ 0 → luôn *Ổn định*.
- **Hàng đang về** = phần chưa nhận của lệnh Đã phát hành / Đang SX / Nhận một phần. Lệnh Nháp không tính, hiện riêng ở cột "Nháp"; "Gợi ý sau khi trừ lệnh Nháp" coi Nháp như đang về.
- Tốc độ tính theo ngày dữ liệu đã nhập; ngày chưa nhập file coi như 0 bán → tốc độ có thể bị thấp.

### 3.3 Phân tích bán hàng [Đã test]
- **ABC:** xếp theo số bán giảm dần; sản phẩm là A nếu tỷ trọng tích lũy *trước nó* < 80%, B nếu < 95%, còn lại C; bán 0 → C. Ví dụ 70/20/6/4/0 (tổng 100) → A, A, B, C, C.
- **Sell-through** = đã bán ÷ (đã bán + tồn sổ kho, tồn âm tính 0). Ví dụ 30 bán, 70 tồn → 30%.
- Xu hướng = (7 ngày gần nhất − 7 ngày liền trước) ÷ 7 ngày liền trước.
- Tốc độ trong kỳ = số bán ÷ số ngày đã qua của kỳ; mốc 7/14/30 ngày tính đến `min(đến-ngày, hôm nay)`.
- Số lượng là **đơn vị bán** (một set = 1), lấy từ hàm dùng chung `units_sold_by_day_code` (TikTok/Shopee từ file đã nhập; bán lẻ hoàn thành; sỉ/nội bộ đã xác nhận hoặc hoàn thành).

### 3.4 Trạng thái lệnh sản xuất [Đã test]
Nháp → Đã phát hành → Đang sản xuất → (hệ thống) Nhận một phần → Đã nhận đủ → Đã đóng; nhánh Hủy.

| Từ | Được phép chuyển tay sang |
|---|---|
| Nháp | Đã phát hành, Đã hủy |
| Đã phát hành | Đang sản xuất, Đã hủy |
| Đang sản xuất | Đã hủy |
| Nhận một phần | Đã đóng |
| Đã nhận đủ | Đã đóng |
| Đã đóng / Đã hủy | (không) |
"Nhận một phần" và "Đã nhận đủ" chỉ do phiếu nhập tạo ra. Lệnh Đã phát hành cũng nhận hàng được (không bắt buộc qua "Đang SX"). Thông báo khi sai (409):
- *"Không thể chuyển từ 'Nháp' sang 'Đã nhận đủ'."* (dạng chung, tên trạng thái theo tiếng Việt)
- *"Trạng thái này do hệ thống tự cập nhật khi ghi nhận phiếu nhập hàng, không đổi tay được."*
- *"Lệnh đã có hàng nhập về, không hủy được; hãy Đóng lệnh."*
- Phát hành thiếu điều kiện (422): *"Chưa đủ điều kiện phát hành lệnh."* + *"Cần chọn nhà cung cấp / xưởng trước khi phát hành."* / *"Cần nhập hạn giao trước khi phát hành."*
- Sửa lệnh không phải Nháp: *"Chỉ lệnh Nháp mới sửa được nội dung. Lệnh đã phát hành chỉ sửa hạn giao và ghi chú (mục 'Điều chỉnh')."*
- Xóa lệnh không phải Nháp: *"Chỉ lệnh Nháp mới được xóa; lệnh khác hãy Hủy hoặc Đóng để giữ lịch sử."*
- Điều chỉnh lệnh đã đóng/hủy/nháp: *"Chỉ điều chỉnh được lệnh đang mở (đã phát hành, đang sản xuất, nhận một phần)."*; không đổi gì: *"Không có thay đổi nào để lưu."*
- Xung đột phiên bản: *"Lệnh đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu."* (409, kèm bản hiện tại).
- Lỗi form lệnh (422 *"Lệnh sản xuất không hợp lệ."*): thiếu dòng; thiếu mã; số lượng không phải số nguyên 1–1.000.000; đơn giá không hợp lệ; trùng sản phẩm+phân loại; *"Hạn giao phải sau hoặc bằng ngày bắt đầu dự kiến."*
- Số lệnh: `PO-YYYYMMDD-###` (ngày tạo, tăng dần trong ngày). Giá trị: đặt = Σ SL×đơn giá; đã nhận; còn phải nhận = Σ max(0, đặt−nhận)×đơn giá. Ví dụ 100×30.000 + 50×20.000 = **4.000.000 ₫**.
- Mọi thay đổi (tạo, sửa, đổi trạng thái, điều chỉnh, nhập hàng, hủy phiếu) ghi vào **lịch sử lệnh**.

### 3.5 Phiếu nhập hàng [Đã test]
- Số phiếu `GR-YYYYMMDD-###` (theo ngày nhận, múi giờ máy chủ).
- Lệnh phải ở trạng thái Đã phát hành / Đang SX / Nhận một phần, nếu không (409): *"Lệnh PO-… đang ở trạng thái '…', không nhận hàng được (chỉ nhận cho lệnh đã phát hành / đang sản xuất / nhận một phần)."*
- **Nhận (qr)** vào kho; **Lỗi (qj)** chỉ ghi nhận, không vào kho. Mỗi dòng phải có qr hoặc qj > 0: *"Dòng i: nhập số lượng nhận hoặc số lượng lỗi…"*. Ngày nhận không ở tương lai: *"Ngày nhận hàng không được ở tương lai."*
- **Dung sai** (mặc định 5%, chỉnh 0–50% ở Thiết lập): giới hạn tổng = đặt + làm tròn xuống(đặt × dung sai). **Ví dụ:** đặt 100, đã nhận 60: nhận thêm 45 → 105 (chạm giới hạn, vượt đặt → cần ghi chú); nhận thêm 46 → 106 bị từ chối.
  - Vượt dung sai (422 *"Phiếu nhập vượt dung sai hoặc thiếu ghi chú."*): *"MIU88: nhận thêm 46 sẽ thành 106, vượt đặt 100 + dung sai 5% (tối đa 105)."*
  - Vượt đặt, trong dung sai, thiếu ghi chú: *"MIU88: nhận vượt số lượng đặt (105 > 100), cần ghi chú lý do ở dòng này."*
- Ghi sổ kho: mỗi dòng một dòng `production_in` (+qr) với khóa `gr:{id phiếu}:{id dòng}`, đơn giá = đơn giá lệnh (có thể ghi đè), kho = kho phiếu/kho lệnh. Gửi lại cùng `client_key` → trả lại phiếu cũ (HTTP 200), không ghi thêm.
- Sau khi ghi: số đã nhận của dòng lệnh tăng; lệnh thành *Nhận một phần* hoặc *Đã nhận đủ* (mọi dòng nhận ≥ đặt) và ghi ngày hoàn tất.
- **Phiếu đã ghi không sửa được.** Hủy phiếu (bắt buộc lý do ≥ 3 ký tự): phiếu chuyển "Đã hủy", sổ kho ghi **dòng đảo** `adjust` (−qr, khóa `gr-void:…`), số nhận của lệnh giảm lại và trạng thái lệnh tính lại (về Đang SX/Đã phát hành nếu về 0). Dòng sổ kho gốc vẫn giữ. Lỗi: *"Phiếu nhập này đã được hủy trước đó."*; *"Cần nhập lý do hủy phiếu."*; lệnh đã đóng/hủy: *"Lệnh PO-… đã đóng/hủy, không hủy được phiếu nhập; hãy điều chỉnh tồn kho thủ công ở trang Tồn kho."*

### 3.6 Gợi ý giá vốn [Đã test]
Bình quân gia quyền = Σ(SL×đơn giá) ÷ ΣSL trên các dòng có SL>0 và đơn giá>0 của phiếu chưa hủy, làm tròn nửa lên. **Ví dụ:** 100×30.000 + 50×36.000 = 4.800.000 ÷ 150 = **32.000**; giá vốn Tài chính 32.400 → chênh −400 (−1,2%). Không bao giờ ghi vào bảng giá vốn Tài chính (đã test: bảng `unit_costs` không đổi). Với sản phẩm dùng "cấu trúc giá vốn", chỉ liệt kê biến thể, không so sánh số.

### 3.7 Nhập hàng tự động [Đã test]
Ứng viên: trạng thái Sắp hết/Nguy cơ hết hàng và gợi ý > 0. "Chạy" tạo lệnh Nháp theo NCC với số lượng **sau khi trừ lệnh Nháp/đang về**; nếu bằng 0 → bỏ qua với lý do *"Đã có lệnh nháp/đang chạy bao phủ nhu cầu này."* Không chọn sản phẩm → chỉ xử lý sản phẩm bật cờ "tự động". Sản phẩm không nằm trong danh sách ứng viên → *"Không nằm trong danh sách dưới điểm đặt hàng (đủ tồn hoặc chưa có doanh số)."* Hạn giao lệnh = hôm nay + thời gian SX lớn nhất trong lệnh; đơn giá = giá vốn dự kiến (0 nếu chưa có); kho = kho duy nhất đang hoạt động (nếu chỉ có một).
"Tạo lệnh từ gợi ý" (Dự kiến sản xuất) dùng cùng cơ chế; máy chủ **tính lại** gợi ý, không tin số từ trình duyệt.

### 3.8 Giao nhận [Đã test, tính tay]
Lệnh hoàn tất = Đã nhận đủ/Đã đóng có ngày hoàn tất và hạn giao. Đúng hạn: ngày hoàn tất ≤ hạn giao. Trễ trung bình = trung bình max(0, ngày trễ) trên mọi lệnh hoàn tất. Đáp ứng = Σ min(nhận, đặt) ÷ Σ đặt. Ví dụ: 3 lệnh hoàn tất (sớm 2 ngày, trễ 4 ngày, đúng ngày) → đúng hạn 2/3; trễ TB (0+4+0)/3 = 1,33; đáp ứng (100+100+60)/300 = 86,7%. Chỉ tính lệnh hoàn tất trong kỳ; lệnh quá hạn = đang mở và hạn < hôm nay.

### 3.9 Nhập/xuất CSV thiết lập [Đã test]
Tiêu đề: `product_code, lead_time_days, safety_stock_units, target_cover_days, moq, batch_size, supplier_code, planned_unit_cost, auto_enabled, active` (chấp nhận tiêu đề tiếng Việt "Mã sản phẩm"…). Ô trống giữ giá trị hiện có/mặc định. Lỗi trả theo dòng: *"Dòng 3 (MIU88): …"*, *"Mã nhà cung cấp 'X' không có trong Dữ liệu gốc (loại NCC)."*, *"Mã MIU88 xuất hiện nhiều lần trong file."*, *"Không tìm thấy dòng tiêu đề: cần cột 'product_code' (hoặc 'Mã sản phẩm')."*, *"File tối đa 5.000 dòng."*; lưu khi còn lỗi: *"File còn dòng lỗi, chưa lưu gì. Sửa file rồi tải lại."* ⚠ Xem mục 10: số có dấu chấm/phẩy hàng nghìn bị đọc sai.

---

## 4. Dữ liệu

Mọi bảng có `workspace_id`. Tiền: số nguyên VND.

| Bảng | Trường chính | Ràng buộc duy nhất | Bất biến / xóa |
|---|---|---|---|
| `production_settings` | product_code, lead_time_days, safety_stock_units, target_cover_days, moq, batch_size, default_supplier_partner_id, planned_unit_cost, auto_enabled, active, version | (workspace, product_code) | Có thể sửa (version CAS) hoặc "đặt lại" = xóa dòng |
| `production_orders` | number, supplier_partner_id, warehouse_id, planned_start, due_date, status, source (manual/forecast/auto), note, issued_on, completed_on, version | (workspace, number) | Chỉ xóa được khi Nháp; hủy/đóng giữ nguyên lịch sử |
| `production_order_lines` | product_code, variation, qty_ordered, qty_received, qty_rejected, unit_cost, note | — | Sửa nội dung chỉ khi Nháp; qty_received/qty_rejected do phiếu nhập cập nhật |
| `production_order_events` | at, user_id, action, data (JSON) | — | Chỉ thêm; bị xóa cùng lệnh Nháp |
| `goods_receipts` | number, production_order_id (có thể trống), warehouse_id, received_at, received_by, note, status (posted/void), client_key, void_* | (workspace, number); (workspace, client_key) | **Bất biến** sau khi ghi; chỉ chuyển sang void kèm bút toán đảo |
| `goods_receipt_lines` | order_line_id, product_code, qty_received, qty_rejected, unit_cost, over_receipt, note | — | Bất biến |
| `production_reorder_runs` | at, run_by, params, created_orders (JSON), skipped (JSON), candidates | — | Chỉ thêm |
| `settings` (bảng dùng chung) | key `production.params`: receipt_tolerance_pct (mặc định 5), forecast_window | (workspace, key) | — |
| `stock_movements` (bảng dùng chung) | Phân hệ ghi `production_in` (+) và `adjust` (đảo khi hủy phiếu) | (workspace, ref_key) | Không sửa/xóa dòng cũ |

Ghi chú: xóa đối tác/kho ở Dữ liệu gốc đặt trường tham chiếu về trống (SET NULL), không xóa lệnh. [Chưa kiểm chứng cách Dữ liệu gốc chặn xóa NCC đang có lệnh.]

---

## 5. API (tiền tố `/api/production`)

Quyền: **Đọc** = owner/admin/manager/accountant/warehouse; **Ghi** = owner/admin/manager (xem mục 6). Thiếu quyền → 403; chưa đăng nhập → 401.

| Method | Đường dẫn | Quyền | Ghi chú |
|---|---|---|---|
| GET | `/lookups` | Đọc | NCC, kho, sản phẩm, tham số, nhãn trạng thái |
| GET / PUT | `/params` | Đọc / Ghi | dung sai 0–50 %, cửa sổ mặc định |
| GET | `/settings` | Đọc | mặc định, khoảng, danh sách |
| PUT | `/settings/{code}` | Ghi | tạo/sửa; sửa cần `version` |
| DELETE | `/settings/{code}` | Ghi | đặt lại mặc định (204; 404 nếu chưa có) |
| GET | `/settings-export` | Đọc | CSV UTF-8 |
| POST | `/settings-import?commit=` | Ghi | multipart `file`; không `commit` = xem trước |
| GET | `/forecast` | Đọc | `window, as_of, status, q, include_inactive` |
| GET | `/analysis` | Đọc | `date_from, date_to` (≤ 400 ngày) |
| GET | `/orders` | Đọc | `status, q, supplier_id, open_only, overdue_only, limit` |
| POST | `/orders` | Ghi | tạo Nháp (201) |
| POST | `/orders/from-forecast` | Ghi | `product_codes, window, qty_overrides, skip_covered` (201) |
| GET | `/orders/{id}` | Đọc | kèm lịch sử, phiếu nhập |
| PUT | `/orders/{id}` | Ghi | chỉ Nháp, cần `version` |
| POST | `/orders/{id}/amend` | Ghi | hạn giao + ghi chú |
| POST | `/orders/{id}/status` | Ghi | `status, version, reason` |
| DELETE | `/orders/{id}` | Ghi | chỉ Nháp (204) |
| GET | `/receipts` | Đọc | `order_id, status, product_code, date_from, date_to` |
| POST | `/receipts` | Ghi | 201 mới / 200 nếu trùng `client_key` |
| GET | `/receipts/{id}` | Đọc | |
| POST | `/receipts/{id}/void` | Ghi | `reason` ≥ 3 ký tự |
| GET | `/cost-suggestions` | Đọc | giá vốn Tài chính chỉ hiện cho owner/admin |
| GET | `/auto-reorder` | Đọc | ứng viên |
| POST | `/auto-reorder/run` | Ghi | `product_codes` (trống = theo cờ tự động), `window` |
| GET | `/auto-reorder/runs` | Đọc | nhật ký |
| GET | `/history` | Đọc | `date_from, date_to` |

Sổ kho dùng chung (không thuộc phân hệ này nhưng màn Tồn kho dùng): `GET /api/inventory/levels|movements|units-sold` (đọc, quyền production), `POST /api/inventory/adjust` và `/sync-sales` (ghi, quyền production).

---

## 6. Phân quyền theo vai trò [Đã test: viewer, warehouse, accountant, manager]

| Vai trò | Xem (Dự kiến, Lệnh, Nhập hàng, Tự động, Lịch sử, Phân tích, Tồn kho, Thiết lập) | Ghi (tạo/sửa lệnh, nhập hàng, hủy phiếu, thiết lập, điều chỉnh/đồng bộ kho, chạy tự động) | Thấy giá vốn Tài chính trong gợi ý |
|---|---|---|---|
| owner, admin | Có | Có | Có |
| manager | Có | Có | Không |
| accountant | Có | Không | Không |
| warehouse | Có | Không | Không |
| viewer | **Không** (403, không vào được module) | Không | Không |
Lưu ý: vai trò `warehouse` hiện chỉ đọc ở module này (theo ma trận chung `MODULE_ACCESS`), nên nhân viên kho không tự ghi phiếu nhập được — xem mục 9.
Cách ly workspace: mọi truy vấn lọc theo workspace; id lệnh/phiếu/NCC/kho của workspace khác trả 404 hoặc 422 [Đã test].

---

## 7. Liên kết với phân hệ khác

**Đọc:**
- Dữ liệu gốc: Sản phẩm (tên, trạng thái), Đối tác loại NCC, Kho.
- Đơn hàng/Tài chính: hàm dùng chung `units_sold_by_day_code` (đơn TikTok/Shopee từ file đã nhập, bán lẻ, sỉ, nội bộ).
- Tài chính: `UnitCost`, `CostStructure` (chỉ đọc, chỉ cho owner/admin).
- Sổ kho: `stock_levels` (tồn).

**Ghi:**
- Sổ kho `stock_movements`: `production_in` khi ghi phiếu; `adjust` khi hủy phiếu; `adjust/scrap/receipt` khi điều chỉnh tay; `sale` khi "Đồng bộ xuất bán" (hàm dùng chung).
- Nhật ký `audit_logs` (mỗi thao tác ghi).
- **Không** ghi gì vào bảng Tài chính.

**KPI cho BI** (`services/production_kpis.py`, đơn vị `pct` thang 0–100) [Đã test]:
| Khóa | Ý nghĩa | Hướng tốt |
|---|---|---|
| production.stockout_risk | số SP Nguy cơ hết hàng | giảm |
| production.overstock | số SP Tồn dư | giảm |
| production.open_order_value | giá trị còn phải nhận của lệnh đang mở (VND) | giảm |
| production.overdue_orders | số lệnh quá hạn | giảm |
| production.units_received | hàng nhận về trong kỳ | tăng |
| production.on_time_rate | % giao đúng hạn (chỉ xuất hiện khi có lệnh hoàn tất trong kỳ) | tăng |
| production.fill_rate | % đáp ứng (như trên) | tăng |

**Cảnh báo cho BI:**
| Mã | Điều kiện | Mức |
|---|---|---|
| production.below_reorder_point | SP Sắp hết/Nguy cơ hết hàng có gợi ý > 0 | danger nếu có SP Nguy cơ hết hàng, ngược lại warning |
| production.selling_without_stock | bán trong 7 ngày gần nhất nhưng tồn sổ kho ≤ 0 | warning |
| production.overdue_orders | có lệnh mở quá hạn | danger nếu trễ nhất > 7 ngày, ngược lại warning |
| production.over_receipts | có phiếu nhập vượt số đặt trong kỳ | info |
Dữ liệu trống không gây lỗi (trả danh sách rỗng) [Đã test]. Đã kiểm tra BI registry đọc được provider [Đã test].

---

## 8. Kiểm thử

- `tests/test_production_engine.py`: **17 test** hàm thuần (tính tay): tốc độ/pha trộn, xu hướng, ngày tồn & điểm đặt, gợi ý (MOQ/lô/0), trạng thái, `plan_product` (mặc định, tốc độ 0, cửa sổ, Nháp), ABC, sell-through, máy trạng thái (cho phép & cấm), kiểm tra lệnh, đánh số & tổng, dung sai, trạng thái sau nhập, giá vốn bình quân, thống kê giao nhận.
- `tests/test_production.py`: **23 test** API trên PostgreSQL thật: ma trận vai trò; cách ly workspace (đọc/ghi/ID ngoại); thiết lập (mặc định, khoảng, version 409, NCC sai); CSV xuất/nhập (xem trước, lưu, lỗi toàn phần); dự báo có số tính tay; Nháp vs đang về; vòng đời lệnh; phát hành thiếu điều kiện; điều chỉnh có lịch sử; xóa chỉ Nháp, hủy giữ lịch sử; tạo từ gợi ý theo NCC & không trùng; nhập hàng → trạng thái lệnh + sổ kho; idempotent (`client_key` và `ref_key`); dung sai & ghi chú; kiểm tra phiếu; hủy phiếu (đảo sổ kho, trạng thái lệnh); không hủy lệnh đã nhận; gợi ý giá vốn không đụng Tài chính & ẩn theo vai trò; nhập hàng tự động idempotent + nhật ký; bảng điểm giao nhận; phân tích ABC/kênh; điều chỉnh kho bắt buộc ghi chú & đồng bộ xuất bán idempotent; KPI/cảnh báo.
- Tổng: **40 test của phân hệ**; toàn bộ backend 384 test đạt trên DB test riêng (sau khi tạo lại schema, vì DB test cũ lệch cột của phân hệ khác).
- Frontend: `tsc` không lỗi ở file phân hệ; **không có test tự động cho giao diện**.

---

## 9. Giả định & quyết định cần chủ sản phẩm duyệt

1. Công thức gợi ý/ngưỡng trạng thái (mục 3.2): trọng số 0,5/0,3/0,2; "Tồn dư" khi > 2×(SX + tồn mục tiêu) ngày; "Nguy cơ hết hàng" so với nhu cầu trong thời gian SX. Hệ số 2 và trọng số đang cố định trong mã, chưa chỉnh được trên giao diện.
2. Lệnh Nháp **không** tính là hàng đang về.
3. Hàng lỗi (`qty_rejected`) không vào kho và không tính vào số đã nhận của lệnh. Lệnh "Đã nhận đủ" khi mọi dòng nhận ≥ đặt.
4. Dung sai 5% áp dụng toàn workspace, theo từng dòng lệnh; vượt đặt trong dung sai cần ghi chú.
5. Phiếu nhập bất biến; hủy bằng dòng đảo. Không hủy phiếu của lệnh đã Đóng/Hủy.
6. Không hủy được lệnh đã có hàng nhập (phải Đóng). Lệnh đã Đóng không mở lại.
7. Quyền ghi = owner/admin/manager; **vai trò kho chỉ đọc** ở module này (theo ma trận chung). Nếu muốn thủ kho tự nhập hàng thì cần đổi `MODULE_ACCESS` (file dùng chung).
8. Giá vốn Tài chính chỉ owner/admin thấy trong gợi ý; manager thấy giá nhập bình quân nhưng không thấy giá Tài chính.
9. Nhập hàng tự động: chỉ chạy tay; chỉ tạo Nháp, không tự phát hành.
10. Ngày/giờ theo múi giờ của máy chủ.
11. Tham số "cách tính tốc độ bán mặc định" (`forecast_window`) được lưu nhưng các trang Dự kiến/Tự động hiện luôn mở với "Pha trộn" (chưa đọc tham số này) — cần quyết định bỏ hay nối vào trang. [Dựa trên đọc mã: Forecast.tsx và AutoReorder.tsx khởi tạo `useState<Window>('blend')`.]
12. KPI tỷ lệ phần trăm dùng thang 0–100; KPI giao nhận biến mất (không hiện 0%) khi kỳ chưa có lệnh hoàn tất.

---

## 10. Giới hạn, chưa làm, chưa kiểm chứng

**Chưa làm:** chạy nền/lịch tự động; kết nối API sàn; ghi giá vốn sang Tài chính; BOM/nguyên liệu; công suất xưởng; công nợ NCC; xuất PDF/Excel lệnh; email/Zalo gửi NCC; phân quyền riêng cho thủ kho; nhiều kho trong dự báo (dự báo dùng tổng tồn mọi kho); biểu đồ lịch sử dự báo.

**Giới hạn/lỗi đã biết khi viết tài liệu:**
- ⚠ **Nhập CSV: số có dấu phân cách hàng nghìn bị đọc sai.** `parse_num` đọc `30.000` và `30,000` đều thành **30**. Nên dùng số thuần (`30000`). Đây là hành vi của hàm dùng chung `engines/common.parse_num` mà phân hệ gọi (đã chạy thử).
- Màn Lệnh sản xuất: bộ lọc tìm kiếm (`q`) và "chỉ quá hạn" áp **sau** giới hạn 200 lệnh gần nhất; các ô tổng hợp tính trên danh sách đang lọc (đổi theo bộ lọc).
- Lịch sử phiếu nhập trên trang chỉ hiện 100 phiếu gần nhất; sổ kho 200 dòng.
- Tồn kho theo từng kho: dòng xuất bán do "Đồng bộ xuất bán" (hàm dùng chung) không gắn kho, nên lọc theo kho sẽ không thấy phần xuất bán.
- Đồng bộ xuất bán không thể tự biết ngày chưa nhập file → tồn sổ kho có thể cao hơn thực tế.
- `/api/inventory/movements` và `/units-sold` trả lỗi 500 nếu truyền ngày sai định dạng (hàm dùng chung).

**Chưa kiểm chứng:** bíp WebAudio; tải CSV bằng trình duyệt; xem trước/lưu nhập CSV trên giao diện; hộp Điều chỉnh hạn giao, Hủy phiếu, Điều chỉnh tồn, Đồng bộ xuất bán trên giao diện (API đã test); giao diện ở vai trò chỉ xem; đồng thời nhiều người ghi phiếu cùng lúc (dựa vào khóa dòng lệnh + ràng buộc duy nhất, chưa test tải); cách Dữ liệu gốc xử lý xóa NCC đang dùng.

---

## 11. Kịch bản test thủ công với dữ liệu demo

**Chuẩn bị:** chạy `seed_demo.py` rồi `seed_production.py` (backend `http://127.0.0.1:8000`), mở `http://localhost:5173`, đăng nhập `demo@example.com` / `demo-pass-123` (vai trò owner). Kỳ trên thanh trên cùng: **Tháng này**.
Dữ liệu seed (ngày tương đối so với hôm nay, "h" = hôm nay): NCC `NCC-XUONG1` (Xưởng may Phú Thọ), `NCC-XUONG2` (Xưởng may Bình Dương); kho `HN`.
Thiết lập: MIU88 (SX 12 ngày, an toàn 30, mục tiêu 30, MOQ 100, lô 50, NCC1, 32.400 ₫, tự động); MIU86 (10/20/25/100/50, NCC1, 28.080, tự động); MIU99 (14/15/30/50/25, NCC2, 30.240); MIU25 (21/10/30/30/10, NCC2, 115.000); MIU68 (14/10/30/50/10, NCC1, 34.000, tự động).
Tồn đầu kỳ: MIU88 65, MIU86 20, MIU99 50, MIU25 25, MIU68 20; sau đó đồng bộ xuất bán 35 ngày.
Lệnh: #1 (NCC1: MIU88 60, MIU86 20; hạn h−12) nhận đủ ngày h−10 → **trễ 2 ngày**; #2 (NCC2: MIU99 60; hạn h−5) nhận đủ h−8 → **đúng hạn**; #3 (NCC1: MIU68 150, MIU88 60; hạn h+6) mới nhận MIU68 80, MIU88 20 → **Nhận một phần**; #4 (NCC2: MIU25 40; hạn h−4) **Đã phát hành, chưa nhận, quá hạn 4 ngày**; #5 Nháp (NCC1: MIU86 150; hạn h+12). Seed còn chạy "Nhập hàng tự động" một lần.
Doanh số demo chỉ có trong **tháng hiện tại** nên các con số dự báo (tốc độ, trạng thái) phụ thuộc ngày trong tháng; ví dụ ngày 25/11/2026 ghi nhận được: MIU86 Nguy cơ hết hàng, MIU88 Sắp hết, MIU99 Ổn định, MIU25 & MIU68 Tồn dư [Đã xem trên trình duyệt]. Các bước dưới đây dùng các giá trị bạn tự nhập nên kết quả xác định.

### A. Xem dữ liệu có sẵn
1. Menu **Quản lý sản xuất → Dự kiến sản xuất**. *Mong đợi:* bảng 5 sản phẩm; ô tổng hợp có số; mỗi dòng có nhãn trạng thái; ghi chú cuối trang nói tồn chỉ giảm sau "Đồng bộ xuất bán".
2. Bấm mã **MIU88**. *Mong đợi:* mở danh sách "Cách tính" 4 dòng (tốc độ, ngày tồn, điểm đặt hàng, nhu cầu) và bảng thông số (SX 12 ngày, an toàn 30, mục tiêu 30, MOQ 100/lô 50).
3. Đổi "Tốc độ bán tính theo" sang **7 ngày gần nhất** rồi **30 ngày**. *Mong đợi:* cột Bán/ngày và Gợi ý đổi theo; dòng giải thích đổi câu mô tả.
4. Menu **Lệnh sản xuất**. *Mong đợi:* các lệnh PO-… ở các trạng thái trên; lệnh #4 có nhãn đỏ "Trễ N ngày"; ô "Quá hạn giao" = 1.
5. Menu **Lịch sử & giao nhận**. *Mong đợi:* Giao đúng hạn ≈ 50% (1/2 lệnh hoàn tất), trễ trung bình 1,0 ngày, lệnh quá hạn 1; bảng điểm có 2 NCC; dòng thời gian có phiếu nhập.

### B. Vòng đời lệnh (số tự nhập)
6. **Lệnh sản xuất → Tạo lệnh.** Chọn NCC *Xưởng may Phú Thọ*, kho *Kho Hà Nội*, giữ ngày; thêm dòng: mã `MIU86`, SL `100`, đơn giá `20000`. Bấm **Lưu lệnh Nháp**. *Mong đợi:* thông báo "Đã tạo lệnh PO-… (Nháp)"; dòng mới hiện giá trị **2.000.000 ₫**, trạng thái Nháp.
7. *Âm tính:* Tạo lệnh, để trống mã sản phẩm, bấm Lưu. *Mong đợi:* "Dòng 1: chọn hoặc nhập mã sản phẩm." Thử SL `0` → "số lượng phải là số nguyên từ 1".
8. Sửa lệnh vừa tạo: đổi SL thành `120` → Lưu. *Mong đợi:* giá trị **2.400.000 ₫**.
9. Bấm **Phát hành** → xác nhận. *Mong đợi:* trạng thái "Đã phát hành"; không còn nút Sửa/Xóa; có nút Điều chỉnh, Nhập hàng, Bắt đầu sản xuất, Hủy.
10. *Âm tính:* Tạo thêm lệnh Nháp không chọn NCC, bấm Phát hành. *Mong đợi:* lỗi "Chưa đủ điều kiện phát hành lệnh" kèm "Cần chọn nhà cung cấp / xưởng trước khi phát hành."
11. Lệnh Đã phát hành → biểu tượng **Điều chỉnh** (lịch): đổi hạn giao lùi 7 ngày, lý do "NCC báo dời lịch" → Lưu. *Mong đợi:* thông báo thành công; **Xem** lệnh → mục "Lịch sử lệnh" có "Điều chỉnh hạn giao / ghi chú: hạn giao dd/mm → dd/mm · lý do…".
12. Xóa lệnh Nháp ở bước 10 (biểu tượng thùng rác → xác nhận). *Mong đợi:* biến mất. Với lệnh Đã phát hành không có nút xóa.

### C. Nhập hàng, dung sai, sổ kho (dùng lệnh ở bước 6, MIU86 SL 120)
13. Menu **Tồn kho**, ghi lại tồn MIU86 (= T0).
14. Menu **Nhập hàng về**, chọn lệnh vừa phát hành. Ô quét tự focus: gõ `miu86` Enter 3 lần (mỗi lần +1, có tiếng bíp), sau đó ghi vào ô "Nhận lần này" số `60`. Bấm **Ghi nhận phiếu nhập**. *Mong đợi:* khung xanh "Đã ghi nhận phiếu GR-…: nhập 60 cái vào kho"; lệnh → "Nhận một phần"; "Vừa ghi nhận" có dòng mới.
15. Quay lại **Tồn kho**. *Mong đợi:* MIU86 = T0 + 60; Sổ kho có dòng "Nhập từ sản xuất +60".
16. *Âm tính – vượt dung sai:* chọn lại lệnh (đặt 120, đã nhận 60; giới hạn = 120 + 5% = 126), "Nhận lần này" = `67` (tổng 127). *Mong đợi:* dòng tô đỏ "Vượt đặt + dung sai 5% (tối đa 126)"; bấm Ghi nhận bị chặn với thông báo đỏ.
17. *Âm tính – cần ghi chú:* nhập `62` (tổng 122 > 120 nhưng ≤ 126). *Mong đợi:* dòng tô vàng "Vượt số lượng đặt… cần ghi chú"; bấm Ghi nhận không có ghi chú → báo "cần ghi chú lý do". Điền ghi chú "NCC giao dư" → ghi nhận thành công; lệnh → **Đã nhận đủ**; phiếu có nhãn "Vượt SL đặt".
18. *Âm tính:* chọn lại lệnh trong danh sách. *Mong đợi:* lệnh đã nhận đủ không còn trong danh sách chờ hàng.
19. **Hủy phiếu**: ở "Lịch sử phiếu nhập" bấm Hủy phiếu ở phiếu 62 cái, lý do rỗng → nút Hủy bị khóa; nhập "nhập nhầm" → Hủy phiếu. *Mong đợi:* phiếu "Đã hủy"; Tồn kho giảm 62; Sổ kho có dòng "Điều chỉnh −62" ghi "Hủy phiếu nhập GR-…"; lệnh trở lại "Nhận một phần". Hủy lại lần nữa không còn nút.
20. **Gợi ý giá vốn** (cuối trang Nhập hàng về): *Mong đợi:* hàng MIU86 với giá nhập bình quân **20.000 ₫**; nếu Tài chính có giá vốn riêng MIU86, hiện kèm chênh lệch; link "Mở Tài chính > Giá vốn". Kiểm tra Tài chính > Giá vốn: **không** bị đổi.
21. Lệnh còn "Nhận một phần" → **Đóng lệnh** → xác nhận. *Mong đợi:* "Đã đóng"; không còn nút nhận hàng. *Âm tính:* lệnh có hàng đã nhận không có nút Hủy (chỉ Đóng).

### D. Tạo lệnh từ gợi ý & nhập hàng tự động
22. **Dự kiến sản xuất**: bấm "Chọn các mục cần sản xuất", rồi **Tạo lệnh từ gợi ý**. *Mong đợi:* hộp xác nhận liệt kê sản phẩm; sau khi xác nhận có thông báo xanh với số lệnh Nháp (mỗi NCC một lệnh), sản phẩm đã có Nháp bao phủ được liệt kê là bỏ qua. Bấm lại ngay → các sản phẩm đó bị bỏ qua (không tạo trùng).
23. **Nhập hàng tự động**: bảng chỉ có sản phẩm Sắp hết/Nguy cơ hết hàng. Bấm **Chạy theo cờ tự động**. *Mong đợi:* kết quả "Lần chạy #n: tạo X lệnh Nháp, bỏ qua Y" (X có thể bằng 0 nếu các Nháp ở bước 22 đã bao phủ nhu cầu; khi đó mỗi sản phẩm bị bỏ qua với lý do "Đã có lệnh nháp/đang chạy bao phủ nhu cầu này."); chạy lần hai: tạo 0; Nhật ký có thêm 2 dòng.

### E. Thiết lập & CSV
24. **Thiết lập sản phẩm & dữ liệu**: sửa MIU99 → Thời gian sản xuất `400` → Lưu. *Mong đợi:* lỗi "số nguyên từ 0 đến 365". Đổi `20` → Lưu thành công; chuyển về **Dự kiến sản xuất** thấy điểm đặt hàng MIU99 đổi.
25. Bấm **Xuất CSV** → mở file có 5 dòng sản phẩm. Sửa một dòng: `lead_time_days` = `abc`, thêm dòng `supplier_code` = `KHONGCO`. **Nhập → Xem trước**. *Mong đợi:* ô cảnh báo vàng, danh sách lỗi theo dòng, nút Lưu bị khóa. Sửa file đúng, xem trước lại → "Hợp lệ" → **Lưu**.
26. Thử `planned_unit_cost` ghi `30.000` → sau khi lưu giá vốn dự kiến là **30** (lỗi đã biết, mục 10); ghi `30000` thì đúng.
27. **Đặt lại** một sản phẩm → xác nhận. *Mong đợi:* sản phẩm hiện nhãn "Mặc định" với SX 14 ngày, tồn mục tiêu 30, MOQ 1, lô 1.
28. Tham số chung: đặt dung sai `0` → Lưu; lặp lại bước 16-17 trên lệnh mới: nhận 101/100 phải bị từ chối. Đặt lại `5`.

### F. Tồn kho
29. **Tồn kho → Điều chỉnh tồn**: mã `MIU99`, SL `-5`, lý do để trống → Ghi. *Mong đợi:* "Cần ghi lý do điều chỉnh". Nhập lý do "kiểm kê" → tồn MIU99 giảm 5, Sổ kho có dòng mới.
30. **Đồng bộ xuất bán từ đơn hàng** → xác nhận → ghi lại tồn các mã; bấm lần hai. *Mong đợi:* thông báo xanh "Đã đồng bộ N đơn vị…" và tồn **không đổi** sau lần hai.

### G. Phân tích
31. **Phân tích bán hàng**. *Mong đợi:* tổng đã bán > 0; biểu đồ đường/tròn/cột hiển thị; nhóm A có ≥ 1 sản phẩm; chuyển "Theo tuần" đổi biểu đồ. Đổi kỳ trên thanh trên cùng sang tháng không có đơn → ô "Chưa có số liệu bán hàng trong kỳ".

### H. Phân quyền (cần tạo thêm người dùng) [Chưa kiểm chứng trên giao diện; đã test bằng API]
32. Ở Dữ liệu gốc thêm thành viên vai trò *accountant* (hoặc *warehouse*) rồi đăng nhập: vào được mọi trang Sản xuất, thấy thông báo "Bạn chỉ có quyền xem", không có nút tạo/sửa/ghi nhận. Vai trò *viewer*: không thấy/không vào được module (403 khi gọi API). Vai trò *manager*: ghi được nhưng bảng "Gợi ý giá vốn" ghi "Ẩn theo quyền" ở cột giá vốn Tài chính.
