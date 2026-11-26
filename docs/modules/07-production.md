# Báo cáo phân hệ: Quản lý sản xuất (Production)

Phạm vi tài liệu: backend (`backend/app/models_production.py`, `engines|services|routers/production*`), frontend (`frontend/src/pages/production/*`, `components/production-*`), test (`backend/tests/test_production*.py`), seed (`backend/scripts/seed_production.py`).
Ký hiệu: **[Đã test]** = có test tự động ở backend; **[Đã xem trên trình duyệt]** = agent đã chạy thử giao diện trên máy; **[Chưa kiểm chứng]** = chưa có test hay chạy thử.

---

## 1. Mục tiêu & phạm vi

Phân hệ được viết lại theo **ứng dụng sản xuất mà đội đang dùng** (gọi là "bản gốc"), theo yêu cầu "update theo các bản này nhé, vì đó là logic họ đang dùng rồi": chỗ nào hai bên khác nhau thì làm theo bản gốc. Quy tắc được đọc từ mã nguồn của bản gốc (không chạy bản đó). Các lựa chọn bản gốc không trả lời được nằm ở mục 9, **chưa được chủ sản phẩm duyệt**.

Khác biệt nền tảng so với bản trước của ERP:

| | Bản trước | Hiện nay |
|---|---|---|
| Đơn vị | mã sản phẩm | **SKU = mã + màu + size (S/M/L/XL)** |
| Dự kiến | tốc độ pha trộn, MOQ, điểm đặt hàng | **vòng đời** + tốc độ 2 ngày hoặc TB nhập tay + một chính sách chung |
| Tồn kho dùng để tính | sổ kho ERP | **tồn khai báo theo SKU** (trống khác 0) |
| Nhận hàng | cộng sổ kho, dung sai 5% | **không đổi tồn**, nhận vượt không giới hạn |
| "Nhập hàng tự động" | tự tạo lệnh Nháp | **nhập JSON phiếu kiểm hàng** |

Không có tự động tạo lệnh, không chạy nền, không gọi API sàn hay Lark, không OCR/AI, không ghi gì sang Tài chính.

---

## 2. Màn hình & chức năng

Người không có quyền của một thao tác sẽ không thấy nút đó; máy chủ vẫn kiểm tra quyền ở mỗi yêu cầu.

| Menu | Đường dẫn | Chức năng chính |
|---|---|---|
| Tổng quan sản xuất | `/production/overview` | Số mã/SKU, tồn khai báo, đề xuất gối, tổng đặt/đã nhận/còn chờ, lệnh quá hạn; top 6 SKU cần gối; lọc mã, xưởng, ngày lập lệnh |
| Dự kiến sản xuất | `/production` | Bảng theo SKU, sửa ngay trên ô (bán 2 ngày, TB tay, tồn, đang về, vòng đời, SL test); công thức từng dòng; **Chính sách tồn**; thêm SKU nhiều màu/size; đổi vòng đời theo mã; **Đối soát hàng đang về**; **cập nhật tồn từ file**; nhập file kế hoạch; **Lên lệnh nhanh** (mở trình soạn điền sẵn, chưa lưu thì chưa có lệnh) |
| Gối lệnh sản xuất | `/production/orders` | Trình soạn ma trận mã–màu × S/M/L/XL, ưu tiên và loại hàng; danh sách có 2 loại trạng thái; đổi trạng thái hàng loạt; chi tiết lệnh (nhận hàng, đảo phiếu, nhật ký sửa, ảnh, In/PDF, Excel/CSV); tab **Báo cáo tỷ trọng sản phẩm** và hàng **còn chờ sản xuất** (biểu đồ + bảng) |
| Nhập liệu hàng về | `/production/receipts` | Phiếu theo bao → mã/màu → size; ảnh phiếu kiểm; **Tự động cộng dồn** (xem phân bổ) rồi xác nhận; tab **Báo cáo hàng về** |
| Nhập hàng tự động | `/production/auto` | Dán JSON phiếu kiểm → kiểm tra ánh xạ → tạo **phiếu nháp** |
| Kho ảnh phiếu kiểm | `/production/archive` | Tìm theo mã, màu, lệnh, xưởng, tháng; phân loại lại ảnh; mở phiếu nguồn |
| Lịch sử & giao nhận | `/production/history` | Đợt giao và nhật ký thao tác trong kỳ; mục thu gọn **Giá nhập (tùy chọn)** |
| Phân tích bán hàng | `/production/analysis` | Nhập file đơn TikTok; ma trận mã → màu × size; tín hiệu 2/7 ngày; combo và dòng cần đối soát; **chuyển số bán sang dự báo** |
| Lệnh đã xóa | `/production/deleted` | Lệnh xóa mềm, khôi phục |
| Thiết lập sản phẩm | `/production/products` | Ảnh chung theo mã, ảnh riêng theo màu, loại hàng mặc định (In/Trơn), bổ sung size thiếu |
| Cấu hình & dữ liệu | `/production/config` | Nhập tồn toàn bộ file (admin), nhập file kế hoạch, xuất dữ liệu, quy tắc đổi tên màu, quy ước màu đã nhớ, bảng quyền |
| Sổ kho ERP | `/production/stock` | Màn xem/điều chỉnh sổ kho **dùng chung** (giữ lại; không ảnh hưởng dự kiến sản xuất) |

**[Đã xem trên trình duyệt]** (tài khoản owner, máy chủ riêng, dữ liệu demo): 12 trang mở được không có báo lỗi; ghi nhận hàng giao vượt; thông báo sau khi nhận hàng; Lên lệnh nhanh rồi lưu lệnh; phiếu hàng về phân bổ FIFO và xác nhận; các trạng thái kiểm tra ánh xạ JSON; bề rộng 375px ở trang danh sách lệnh, hộp chi tiết lệnh, ma trận phân tích và báo cáo hàng về. Ở 375px các trang còn lại đã kiểm trước đó không tràn ngang.

---

## 3. Logic nghiệp vụ

Ngày nghiệp vụ tính theo giờ Việt Nam (UTC+7).

### 3.1 SKU và danh mục [Đã test]
- Màu so sánh không phân biệt hoa/thường, **có** phân biệt dấu. Mã tự viết hoa.
- Size chỉ **S, M, L, XL**. XS, XXL, 2XL không tạo được; trong file bán hàng bị xếp vào nhóm loại; cột size cũ trong file tồn không được đọc; XXL không bị đổi thành XL.
- **Tồn trống = chưa nhập**, khác 0.
- SKU đã dùng trong lệnh hoặc biên nhận: không đổi mã/màu/size, không xóa. Mỗi lần sửa kiểm tra `version`.
- Vòng đời: **Mở bán, Tăng trưởng, Giảm sút, Xả kho**. Hệ thống không tự đổi vòng đời. SKU mới là "Mở bán".

### 3.2 Công thức đề xuất gối [Đã test]
Chính sách chung (một cho cả workspace): ngày tồn mục tiêu **5** (1–45), ngày chờ xưởng **3** (0–30), ngày an toàn **0** (0–20), cộng ngày chờ **tắt**, bội số **1** (1–1000).

- `tốc độ = ngày bất thường ? TB nhập tay : (ngày 1 + ngày 2) / 2`
- `số ngày đủ hàng = tồn / tốc độ` (**không** cộng hàng đang về)
- `ngày tính = mục tiêu + an toàn + (cộng ngày chờ ? ngày chờ : 0)`

| Điều kiện (xét theo thứ tự) | Cần đặt | Nhãn |
|---|---|---|
| size đã ngừng | 0 | SIZE ĐÃ NGỪNG |
| chính sách sai | 0 | SỬA CHÍNH SÁCH |
| Xả kho | 0 | XẢ KHO |
| Giảm sút | 0 | DỪNG GỐI |
| Mở bán | SL test (không trừ tồn, không làm tròn bội) | TEST THỦ CÔNG |
| Tăng trưởng, chưa nhập tồn hoặc tốc độ 0 | 0 | THIẾU DỮ LIỆU |
| Tăng trưởng | `ceil(max(0, ceil(tốc độ × ngày tính − tồn − đang về)) / bội) × bội` | CẤP BÁCH nếu cần > 0 và số ngày đủ ≤ ngày chờ + 2; CẦN GỐI nếu cần > 0; còn lại ĐỦ HÀNG |

Ví dụ: ngày 1 = ngày 2 = 20, tồn 30, đang về 10 → cần **60**; bật cộng ngày chờ → **120**. Test đối chiếu công thức trên 400 bộ đầu vào.

### 3.3 Đối soát hàng đang về [Đã test]
`đang về = Σ max(0, đặt − đã nhận)` của lệnh còn hiệu lực. Luôn loại lệnh đã xóa và đã hủy phần còn lại; Nháp và Tạm dừng mặc định loại (có ô bật). Giá trị mới **thay thế** giá trị cũ; SKU không có lệnh phù hợp về 0. Tối đa 2.000 SKU. Xem trước hạn **15 phút**; lệnh hoặc SKU đã đổi → 409. Nhận hàng **không tự** giảm "đang về".

### 3.4 Lệnh sản xuất [Đã test]
- Bắt buộc: xưởng (gõ tự do), người đặt, ít nhất một dòng. Tùy chọn: hẹn giao, mã tự nhập (≤ 90), giờ lập, ghi chú ≤ 3.000. Tối đa 2.000 dòng, số lượng 1–1.000.000, không trùng SKU. Có thể tạo mã–màu–size mới ngay trong lệnh (cùng một giao dịch).
- Mỗi dòng có **ưu tiên** (THƯỜNG, ƯU TIÊN, CẤP BÁCH) và **loại hàng** (In, Trơn, chưa chọn). Danh sách hiện mức cao nhất. Lên lệnh nhanh: SKU nhãn CẤP BÁCH → ưu tiên CẤP BÁCH, còn lại THƯỜNG.
- **Trạng thái nội bộ** (đổi tự do): Nháp, Đã gửi xưởng, Đã xác nhận, Đang sản xuất, Tạm dừng. "Đã gửi xưởng" không gửi gì đi đâu.
- **Trạng thái giao hàng** (suy ra, không lưu): đã hủy → *Đã hủy phần còn lại*; không còn chờ → *Đã giao vượt* nếu có dư, ngược lại *Đã giao đủ*; đã nhận một ít → *Đã giao một phần*; còn lại hiện trạng thái nội bộ. Thiếu và dư tính **từng dòng, không bù chéo**; tiến độ có thể trên 100%.
- **Mã** `LSX-YYYYMMDD-NN`. Mọi mã đã dùng được giữ chỗ vĩnh viễn (không phân biệt hoa/thường), kể cả sau đổi mã hoặc xóa.
- **Sửa** ở mọi trạng thái (trừ đã xóa), bắt buộc lý do 3–450 ký tự và đúng `version`. Dòng đã nhận: không đổi SKU, không xóa, số đặt không thấp hơn `min(số đặt cũ, đã nhận)`. Lệnh đã hủy phải khôi phục mới sửa được dòng. Mỗi lần ghi lưu bản trước/sau.
- **Đổi trạng thái hàng loạt:** tối đa 200 lệnh, cần lý do, **tất cả hoặc không**; không nhận lệnh đã xóa, hủy hoặc giao đủ.
- **Hủy phần còn chờ** (được cả khi đã nhận một phần), **khôi phục phần chờ**, **xóa mềm** mọi lệnh, **khôi phục**: đều cần lý do.

### 3.5 Nhận hàng theo lệnh [Đã test]
- Nhận được ở mọi trạng thái nội bộ; chỉ chặn lệnh đã xóa hoặc đã hủy. **Nhận vượt không giới hạn**, nhận tiếp được sau khi đã đủ.
- Bắt buộc header `Idempotency-Key`. Gửi lại cùng khóa, cùng nội dung và người gửi → trả kết quả cũ (200); khác → 409. Kiểm tra `version` của lệnh.
- Ngày nhận không được ở tương lai. Ghi chú ≤ 1.000 ký tự. Số phiếu `GR-YYYYMMDD-NNN`.
- **Không đổi tồn khai báo, không đổi "đang về", không ghi sổ kho.** Biên nhận lưu tên xưởng và mã–màu–size tại lúc nhận; trigger CSDL chặn sửa/xóa.
- **Đảo phiếu** (phần mở rộng của ERP, chỉ owner/admin): thêm một bản ghi đảo kèm lý do, phiếu gốc giữ nguyên, số đã nhận của lệnh giảm lại; mỗi phiếu đảo một lần; lệnh đã xóa phải khôi phục trước.

### 3.6 Phiếu hàng về và phân bổ [Đã test]
- Phiếu nháp: ngày, xưởng trả hàng, ghi chú, 1–1.000 ô {bao, mã, màu, size, số lượng}. Chỉ người lập hoặc owner/admin mở được. Ô trống phải điền (0 hoặc số thực).
- Chế độ mỗi ô: **tự động**, **chọn lệnh thủ công**, **chưa đối chiếu lệnh**.
- Dòng thủ công giữ chỗ trước. Dòng tự động chỉ lấp phần còn thiếu, **lệnh lập trước nhận trước** (giờ lập → giờ tạo → mã → id). Khớp đúng mã, size, màu (bỏ dấu khi so; ô chọn SKU thủ công không so chữ màu). Nháp/Tạm dừng mặc định bị loại.
- Nếu chưa chọn xưởng mà SKU còn thiếu ở nhiều xưởng → dừng SKU đó. Phần dư chỉ vào lệnh người nhập chỉ định. Ví dụ: lệnh cũ còn 150, lệnh mới còn 200, nhận 300 → 150 + 150.
- Xem trước hạn **15 phút**, gắn với người, phiếu, phiên bản, nội dung phiếu và tình trạng các lệnh liên quan; đổi bất kỳ → 409.
- Xác nhận cần đánh dấu "đã kiểm tra". Còn dư cần đồng ý ghi nhận **và** chọn xưởng. Mỗi lệnh một biên nhận, tất cả trong một giao dịch; gửi lại không ghi đôi. Tối đa 200 lệnh / 1.000 dòng phân bổ.
- **Hàng chưa đối chiếu lệnh** vào sổ riêng chỉ ghi thêm: không trừ nợ lệnh, không đổi tồn, không tạo SKU hay lệnh giả.
- **Quy ước màu** `(mã, chữ trên phiếu) → màu danh mục` chỉ nhớ khi người nhập đánh dấu, không bao giờ ghi đè âm thầm.

### 3.7 Nhập JSON phiếu kiểm ("Nhập hàng tự động") [Đã test]
Chỉ nhận schema `comsflow.production.import.v1` loại `WAREHOUSE_RECEIPT`, trường lạ bị từ chối. ≤ 1.000.000 ký tự, ≤ 2.000 items, ≤ 250 dòng mã–màu. Số lượng 0 được bỏ qua; size đã ngừng có số lượng > 0 bị chặn. Phải xác nhận thông tin chứng từ; dòng `needs_review`, màu gợi ý/đổi tay hoặc giữ chưa đối chiếu phải tick từng dòng. `document_id` duy nhất trong workspace, giữ chỗ ngay khi tạo nháp. Xem trước hạn **30 phút**. Kết quả chỉ là phiếu nháp của mục 3.6, **chưa ghi nhận hàng**.

Mẫu (thay ngày nhận bằng ngày không ở tương lai):
```json
{"schema": "comsflow.production.import.v1", "import_mode": "WAREHOUSE_RECEIPT",
 "document": {"document_id": "PK-DEMO-001", "document_type": "WAREHOUSE_RECEIPT", "receipt_date": "2026-11-26", "supplier": "Xưởng may Phú Thọ (demo)"},
 "items": [{"sku": "MIU88", "color": "Trắng", "size": "M", "quantity": 4, "source_row": 1}]}
```

### 3.8 Ảnh [Đã test phần API]
- Ảnh phiếu kiểm: JPEG/PNG/WebP (nhận diện theo nội dung), mỗi lần ≤ 4 ảnh / 8 MB, mỗi phiếu ≤ 40 ảnh / 80 MB. Ảnh gốc không sửa/xóa; loại, ngày kiểm, ghi chú sửa được (có version). Loại: Phiếu kiểm hàng, Phiếu giao hàng, Biên bản đối soát, Khác.
- Ảnh trùng nội dung đã nằm trong phiếu đã ghi nhận → bị chặn.
- Ảnh của phiếu nháp chỉ người lập và owner/admin thấy. Thêm/phân loại: người lập (còn quyền nhận hàng) hoặc owner/admin.
- Ảnh sản phẩm ≤ 2 MB; đổi loại hàng mặc định **không** sửa lệnh cũ. Ảnh lưu trong PostgreSQL, chỉ tải qua API đã đăng nhập.

### 3.9 File đơn hàng TikTok Shop [Đã test bằng file tự tạo]
- File **xuất đơn hàng theo SKU** (không phải file quyết toán). Cột bắt buộc: `Order ID, Order Status, Created Time, Quantity`. ≤ 10 MB, ≤ 100.000 dòng. Không lưu thông tin người mua.
- **Mã:** MIU lấy từ tên sản phẩm rồi Seller SKU; MAN (tới 4 số, đọc được MAN8688) từ Seller SKU rồi tên; không thấy → `CHƯA RÕ MÃ`.
- **Màu/size:** từ `Variation`, dạng "Đen, M" hoặc "Đen M". Bảng đổi tên màu mặc định cho MIU66, MIU01, MIU37, sửa được ở Cấu hình.
- **4 nhóm:** *excluded* (hủy, chưa thanh toán, trả/hoàn, size đã ngừng) · *combo* (2–5 áo, combo, set: không tự phân bổ) · *unknown* (thiếu mã/màu/size) · *single* (số lượng = Quantity − số hoàn, không âm). Chỉ *single* vào tốc độ bán.
- **Thay thế kỳ:** vô hiệu (không xóa) dòng cũ trong kỳ. **Nhập bổ sung:** cần `Order Line ID` hoặc `SKU ID`; dòng y hệt bỏ qua, dòng đã đổi → 409. Còn dòng lỗi thì không ghi gì.
- **Tốc độ:** nếu file chứa ngày cuối được xuất trong chính ngày đó trước **23:55** thì bỏ ngày đó. `ngày 2` = ngày đủ cuối, `ngày 1` = ngày trước đó; TB2 = tổng 2 ngày / 2, TB7 = tổng 7 ngày / 7. Tăng trưởng nếu TB2/TB7 ≥ 1,2 và chênh ≥ 0,5 (hoặc TB7 = 0, TB2 > 0); Giảm sút nếu ≤ 0,8 và chênh ≤ −0,5; cả hai 0: Chưa rõ; còn lại Duy trì.
- **Chuyển sang dự báo:** chỉ ghi ngày 1, ngày 2 và nguồn; chế độ 7 ngày bật "ngày bất thường" với TB tay = TB7. Giữ nguyên tồn, đang về, vòng đời, SL test. SKU mới: "Mở bán", tồn trống. Không tạo lệnh. Tín hiệu bán **không** tự đổi vòng đời.

### 3.10 File tồn kho và file kế hoạch [Đã test bằng file tự tạo]
- **Tồn** (file xuất từ bảng kiểm kho): mã, màu, ngày kiểm, các cột S/M/L/XL. Lấy ngày kiểm mới nhất theo mã–màu; hai dòng cùng ngày mới nhất → lỗi. Ô trống = 0 (tắt được). Ngày tương lai là lỗi, cũ hơn 7 ngày cảnh báo. Ngày kiểm cũ hơn tồn đang lưu → bỏ qua. SKU lạ bỏ qua (owner/admin có thể bật tạo). Giá trị **thay thế** tồn. manager chỉ cập nhật SKU đã chọn; nhập toàn file là quyền owner/admin. Xem trước hạn 15 phút, tất cả hoặc không.
- **Kế hoạch:** `ma_sp,mau,size,ban_ngay_1,ban_ngay_2,ton_hien_tai,hang_dang_ve,trang_thai_san_pham,ngay_bat_thuong,tb_chuan_thu_cong,sl_test`. Chỉ thêm SKU mới, không ghi đè. Thiếu size hoặc vòng đời sai là lỗi; vòng đời trống = Mở bán; tồn trống = chưa nhập.

### 3.11 Báo cáo và xuất file [Đã test]
- **Tỷ trọng:** lọc ngày lập, lệnh, xưởng, mã; phạm vi còn chờ hoặc tất cả; cơ sở còn chờ hoặc đã đặt. Tỷ trọng trong lệnh luôn chia cho **toàn bộ** lệnh.
- **Còn chờ sản xuất:** theo mã–màu × size, biểu đồ 8 mã lớn nhất + "Khác", xem lệnh nguồn.
- **Hàng về:** đã/chưa đối chiếu theo mã và ngày, không tính phiếu đã đảo. Bảng "còn thiếu" là số **hiện tại**, không cắt theo kỳ.
- Báo cáo mặc định loại Nháp và Tạm dừng. Riêng **Tổng quan** tính mọi lệnh chưa xóa (gồm cả Nháp, Tạm dừng).
- Xuất CSV/XLSX (`orders, archived, skus, sales, reconciliation, production-report, pending-production, receiving`); ô bắt đầu bằng `= + - @` được vô hiệu hóa công thức. File một lệnh có dạng ma trận màu × size để gửi xưởng.

### 3.12 Đơn giá (tùy chọn)
Ẩn sau một ô chọn trong trình soạn lệnh; không bắt buộc. Gợi ý = bình quân gia quyền đơn giá trên phiếu chưa đảo; giá vốn Tài chính chỉ owner/admin thấy. **Không bao giờ ghi sang Tài chính** [Đã test].

---

## 4. Dữ liệu

Mọi bảng của phân hệ có tiền tố **`prd_`**. Dự án chưa có công cụ migration (`create_all` chỉ tạo bảng còn thiếu), nên bảng mới được đặt **tên mới** thay vì sửa bảng cũ.

| Bảng | Nội dung | Ghi chú |
|---|---|---|
| `prd_policies` | chính sách tồn chung | version |
| `prd_variants`, `prd_variant_snapshots` | SKU và lịch sử tồn/đang về | unique (workspace, mã, màu, size) |
| `prd_previews` | bản xem trước của các luồng nhập/đối soát | gắn người tạo |
| `prd_orders`, `prd_order_lines`, `prd_order_codes` | lệnh, dòng, mã đã giữ chỗ | xóa mềm |
| `prd_order_revisions` | nhật ký trước/sau | **chỉ ghi thêm** |
| `prd_receipts`, `prd_receipt_lines`, `prd_receipt_voids` | biên nhận và bản ghi đảo | **chỉ ghi thêm** |
| `prd_sales_imports`, `prd_sales_lines` | file đơn TikTok đã nhập | dòng cũ chỉ bị tắt `active` |
| `prd_incoming_drafts` | phiếu hàng về | |
| `prd_unmatched_receipts` | hàng chưa đối chiếu | **chỉ ghi thêm** |
| `prd_color_aliases` | quy ước màu | |
| `prd_json_sources` | nguồn JSON | **chỉ ghi thêm** |
| `prd_images`, `prd_image_meta` | ảnh phiếu kiểm và phân loại | ảnh gốc **chỉ ghi thêm** |
| `prd_product_photos` | ảnh và loại hàng mặc định | |

- "Chỉ ghi thêm" được chặn bằng trigger PostgreSQL, cài khi bảng được tạo (nằm trong `models_production.py`).
- Bảng cũ `production_settings, production_orders, production_order_lines, production_order_events, production_reorder_runs, goods_receipts, goods_receipt_lines` **không còn được dùng, không bị xóa hay sửa**; dữ liệu trong đó không được chuyển sang. Dòng cũ trong `stock_movements` giữ nguyên.
- Dùng chung: `partners` (xưởng = đối tác loại NCC, tạo nhanh mã `XUONG-###`), `products` (mã mới được tạo thêm, sản phẩm có sẵn không bị sửa), `settings` (khóa `production.color_maps`), `audit_logs`.

---

## 5. API (tiền tố `/api/production`)

| Nhóm | Endpoint | Quyền |
|---|---|---|
| Chung | `GET /lookups, /dashboard, /forecast` | xem |
| Kế hoạch | `PUT /policy` · `POST /catalogue` · `PUT, DELETE /variants/{id}` · `POST /variants/bulk-stage` · `POST /inbound/preview`, `/inbound/{id}/confirm` | plan |
| Lệnh | `GET /orders` (`?deleted=true`), `/orders/{id}` | xem |
| | `POST /orders` · `PUT /orders/{id}` · `POST /orders/bulk-status` · `POST /orders/{id}/cancel, /reopen` | order |
| | `POST /orders/{id}/delete, /restore` | archive |
| Nhận hàng | `POST /orders/{id}/receipts` (header `Idempotency-Key`) | receive |
| | `POST /receipts/{id}/void` | admin |
| | `GET /receipts, /activity, /cost-suggestions` | xem |
| Nhập dữ liệu | `POST /sales/inspect, /sales/preview, /sales/{id}/confirm, /sales/sync` · `PUT /color-maps` · `POST /stock/preview, /stock/{id}/confirm` · `POST /planner/preview, /planner/{id}/confirm` | plan |
| | `GET /sales/report, /color-maps` | xem |
| Phiếu hàng về | `GET, POST /incoming` · `GET, PUT /incoming/{id}` · `POST /incoming/{id}/allocate, /confirm` | receive |
| | `POST /incoming-json/preview, /incoming-json/{id}/create` · `GET /incoming-json`, `/incoming-json/{id}/source` | receive |
| | `GET /color-aliases, /incoming-report` | xem |
| Ảnh | `GET /images, /images/{id}/data, /profiles, /photos` | xem |
| | `POST /images` · `PUT /images/{id}` | receive |
| | `POST /profiles` | plan |
| Báo cáo | `GET /reports/share, /reports/pending, /export/{kind}?format=csv\|xlsx` | xem |

Lỗi: 401 chưa đăng nhập, 403 thiếu quyền, 404 không có (kể cả id của workspace khác), 409 xung đột phiên bản/bản xem trước, 413 file quá lớn, 422 dữ liệu sai (`{message, errors[]}`).

---

## 6. Phân quyền [Đã test]

Quyền chi tiết được kiểm tra trong router của phân hệ (`engines/production.py → ROLE_PERMISSIONS`). Quyền **xem** vẫn theo ma trận chung `MODULE_ACCESS` (không sửa file đó).

| Vai trò | Xem | plan | order | archive | receive | admin |
|---|---|---|---|---|---|---|
| owner, admin | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| manager (người lập kế hoạch) | ✓ | ✓ | ✓ | ✓ | ✓ | – |
| warehouse (thủ kho) | ✓ | – | – | – | ✓ | – |
| accountant | ✓ | – | – | – | – | – |
| viewer | – | – | – | – | – | – |

`admin` gồm: đảo phiếu, nhập toàn bộ file tồn và tạo SKU từ file đó, mở phiếu/ảnh nháp của người khác. Khác bản gốc: ở đó Viewer được xem; Production Planner không được nhận hàng; Manager chỉ xem.

---

## 7. Liên kết với phân hệ khác

- **Dữ liệu gốc:** xưởng ↔ Đối tác loại NCC; mã sản phẩm ↔ Sản phẩm. Màu/size nằm ở bảng riêng của Sản xuất, chưa nối với SKU của Dữ liệu gốc.
- **Sổ kho dùng chung (`stock_movements`):** Sản xuất **không còn ghi** vào sổ này. Nhận hàng sản xuất vì thế **không làm tăng tồn sổ kho** mà WMS, Hàng hoàn và BI đọc; nếu không có nguồn nhập khác (điều chỉnh tay, nhập lại từ hàng hoàn) tồn sổ sẽ thấp dần. Trang "Sổ kho ERP" vẫn cho điều chỉnh và đồng bộ xuất bán; hai thao tác đó không ảnh hưởng dự kiến sản xuất.
- **Đơn hàng / Tài chính:** dự kiến sản xuất chỉ dùng file đơn TikTok nhập tại phân hệ này (không tính Shopee, bán lẻ, đơn sỉ; không dùng dữ liệu Trung tâm dữ liệu), nên số có thể khác báo cáo Tài chính/Đơn hàng. Giao diện ghi rõ nguồn.
- **Đường tắt trong menu** (`frontend/src/lib/apps.ts → RELATED`): Dự kiến → Sản phẩm & SKU; Gối lệnh → Đối tác; Lịch sử → Giá vốn; Phân tích → Đơn hàng; Thiết lập sản phẩm → Sản phẩm & SKU; Sổ kho ERP → Kho; Cấu hình → Tài khoản.
- **Hàng hoàn:** không nối; chỉ trừ cột số lượng hoàn có sẵn trong file TikTok.

**KPI cho BI** (`services/production_kpis.py`):

| Khóa | Ý nghĩa |
|---|---|
| production.critical_skus | số SKU CẤP BÁCH |
| production.suggested_units | tổng số lượng đề xuất gối |
| production.pending_units | xưởng còn nợ (không tính Nháp, Tạm dừng) |
| production.overdue_orders | lệnh quá hạn còn hàng chờ |
| production.units_received | hàng về trong kỳ (cả chưa đối chiếu, trừ phiếu đã đảo) |
| production.unmatched_units | hàng về chưa đối chiếu lệnh trong kỳ |

**Cảnh báo:** `production.critical_skus` (danger) · `production.missing_stock` (SKU tăng trưởng chưa nhập tồn, warning) · `production.overdue_orders` (danger nếu trễ nhất > 7 ngày) · `production.unmatched_receipts` (warning) · `production.over_receipts` (info). Các khóa KPI/cảnh báo cũ (stockout_risk, overstock, open_order_value, on_time_rate, fill_rate, below_reorder_point, selling_without_stock) đã bỏ.

---

## 8. Kiểm thử

**82 test của phân hệ**, chạy trên PostgreSQL thật (DB test riêng):

| File | Số test | Nội dung |
|---|---|---|
| `test_production_engine.py` | 16 | công thức dự kiến (mọi nhánh, 400 đầu vào), tổng và trạng thái, mã lệnh, ngày VN, quyền |
| `test_production.py` | 16 | quyền theo thao tác, cách ly workspace, danh mục, sửa trên ô, lệnh (tạo/sửa/giữ mã/hủy/xóa/hàng loạt), nhận vượt, idempotency, bất biến ở CSDL, đảo phiếu, đối soát hàng đang về |
| `test_production_data.py` | 28 | đọc mã/màu/size, 4 nhóm, tốc độ 2/7, file bị chia dòng, thay thế/bổ sung, chuyển dự báo, quy tắc màu, file tồn, file kế hoạch, xuất file |
| `test_production_incoming.py` | 22 | FIFO và các ca chặn, JSON strict, xác nhận nguyên tử, xem trước cũ, hàng chưa đối chiếu, quy ước màu, ảnh, báo cáo, KPI, đơn giá không đụng Tài chính |

Không có test tự động cho giao diện; frontend được kiểm bằng `npx tsc -b && npx vite build` và xem tay (mục 2). Seed đã chạy hai lần liên tiếp trên DB riêng, lần hai không tạo thêm gì.

---

## 9. Quyết định mặc định và khác biệt chủ ý

### 9.1 Mặc định do **điều phối viên** chọn — chưa được chủ sản phẩm duyệt

| # | Câu hỏi | Đang làm |
|---|---|---|
| D1 | Tồn dùng để dự báo | Tồn khai báo theo SKU; nhận hàng **không** ghi sổ kho |
| D2 | Nhận vượt | Không giới hạn, không bắt ghi chú |
| D3 | Sửa phiếu nhập nhầm | Giữ đảo phiếu, chỉ owner/admin |
| D4 | Tiền | Ẩn khỏi luồng chính |
| D5 | Tính năng riêng cũ | Bỏ tự tạo lệnh và công thức cũ; tên menu theo bản gốc |
| D6 | Vai trò | Bảng ở mục 6 |
| D7 | Nơi lưu màu/size | Bảng riêng của Sản xuất |
| D8 | Kênh bán tính dự báo | Chỉ TikTok, ghi rõ trên giao diện |
| D9 | Tồn từ Lark | Tải file lên; chưa gọi API Lark |
| D10 | Size | S/M/L/XL chỉ trong Sản xuất; đọc được MAN8688 |
| D11 | Dữ liệu thật của đội | Chưa chuyển |
| D12 | Phạm vi đợt này | Đợt 1–3, đợt 4 làm tới mức có thể |
| D13 | Thay đổi CSDL | Không DROP/ALTER; bảng mới tên `prd_*` |
| D14 | Điểm lạ của bản gốc | Sửa, ghi ở 9.2 |

### 9.2 Chỗ làm **khác** bản gốc
1. Ngày nhận ở tương lai bị chặn.
2. Chuyển số bán 2 ngày chỉ gỡ cờ "ngày bất thường" do lần chuyển 7 ngày đặt; cờ người dùng tự bật được giữ. Chọn chuyển **7 ngày** vẫn ghi đè TB tay (như bản gốc), và cờ sau đó được coi là do đồng bộ đặt.
3. File kế hoạch thiếu size là lỗi (bản gốc mặc định "S"); vòng đời sai cũng là lỗi.
4. Đọc được MAN8688 và "Đen M" không có dấu phẩy.
5. Bảng đổi tên màu là dữ liệu sửa được, không viết cứng.
6. Có đảo phiếu (D3).
7. Xưởng gõ tự do được tạo thành Đối tác NCC; mã mới được tạo thành Sản phẩm ở Dữ liệu gốc.
8. File tồn tải lên thay cho đọc Lark qua API.
9. Có đơn giá tùy chọn và gợi ý giá nhập (mục 3.12).
10. Viewer không vào được phân hệ.
11. Giữ trang "Sổ kho ERP".
12. Không có phần giữ lịch sử cho size đã ngừng (bảng mới không có dữ liệu cũ).

---

## 10. Giới hạn, chưa làm, chưa kiểm chứng

**Chưa làm:** nhập JSON sao lưu V9 của bản gốc; kết nối API Lark thật; đăng nhập/quản lý tài khoản theo Lark; chuyển dữ liệu vận hành thật (cả của đội lẫn các bảng cũ của ERP); ghi nhập sản xuất sang sổ kho.

**Giới hạn đã biết:**
- Dòng **hàng chưa đối chiếu** không sửa, không đảo, không gắn lại vào lệnh được (bản gốc cũng chưa gắn lại được). Đảo biên nhận của một phiếu không đảo phần chưa đối chiếu của phiếu đó.
- Sau khi đảo biên nhận, ảnh của phiếu đã xác nhận vẫn bị coi là đã dùng: nhập lại với đúng file ảnh đó sẽ bị chặn.
- Phiếu nháp chưa có chức năng xóa; `document_id` của JSON vẫn bị giữ chỗ dù phiếu nháp không bao giờ được xác nhận.
- Danh sách lệnh, bảng SKU, báo cáo và KPI tải toàn bộ dữ liệu workspace mỗi lần, chưa phân trang phía máy chủ; chưa đo hiệu năng với dữ liệu lớn.
- Tốc độ 7 ngày luôn chia cho 7; ngày chưa nhập file được tính là 0.
- Các bộ MIU25 (set) và MIU68 (cộc/dài tay) chưa có cách biểu diễn riêng trong mô hình màu × size; cần đội xác nhận cách đặt SKU.

**Chưa kiểm chứng:**
- File TikTok thật, file tồn thật và JSON phiếu kho thật (mọi test dùng file tự tạo).
- Nhiều người thao tác đồng thời thật sự (mới test các nhánh bản xem trước đã cũ và gửi lặp).
- Trên trình duyệt: tải và thu nhỏ ảnh, cửa sổ In/PDF, nút tải Excel/CSV, hộp nhập file bán hàng/tồn/kế hoạch, giao diện ở vai trò khác owner.
- Triển khai máy chủ: bảng `prd_*` được `create_all` tạo khi khởi động; chưa chạy thử trên server.

**Cần đội cung cấp:** một file đơn TikTok thật đã ẩn thông tin khách; một bản xuất bảng tồn Lark; một JSON phiếu kho thật; danh sách mã/màu chuẩn.

---

## 11. Kịch bản test thủ công với dữ liệu demo

**Chuẩn bị:** chạy `seed_demo.py` rồi `seed_production.py` (tài khoản demo: xem `docs/README.md` mục 4), đăng nhập vai trò owner. Seed chỉ tạo dữ liệu khi workspace chưa có SKU/lệnh `prd_*`. Mọi mã, xưởng, số liệu là giả lập; ngày tương đối so với hôm nay.

**Seed tạo:** 20 SKU của 3 mã (MIU88, MIU66, MIU37); doanh số 10 ngày đến hôm qua; tồn từ file; MIU88 và MIU66 ở "Tăng trưởng"; MIU37 XL có SL test 20.

| Lệnh | Trạng thái nội bộ | Nội dung sau seed |
|---|---|---|
| LSX-DEMO-01 | Đang sản xuất, **quá hạn** | MIU88 Đen: M 40/40, L 0/30 |
| LSX-DEMO-02 | Đã xác nhận | MIU66 Trắng phối tay đen: S 23/20 (dư 3), M 12/30 |
| LSX-DEMO-03 | Đã gửi xưởng | MIU88 Đen M 15/50 (từ phiếu hàng về demo) |
| LSX-DEMO-04 | Nháp | MIU37 Đen phối hồng M 0/60 |
| LSX-DEMO-05 | (đã xóa mềm) | MIU88 Đen L 15 |

Phiếu hàng về demo còn **6** sản phẩm MIU88 Trắng M chưa đối chiếu lệnh. Làm các bước **theo thứ tự**, ngay sau khi seed.

1. **Tổng quan sản xuất.** *Mong đợi:* 3 mã, 20 SKU; tổng đặt 230, đã nhận 90, còn chờ 143 (gồm lệnh Nháp); 1 lệnh quá hạn.
2. **Dự kiến sản xuất.** *Mong đợi:* tổng đề xuất 52, 2 SKU CẤP BÁCH. MIU88 Trắng M: bán 6 và 6, tồn 19, cần **11**. MIU88 Đen M: tồn 26, đang về 35 → ĐỦ HÀNG.
3. **Chính sách tồn:** bật cộng ngày chờ, lưu. *Mong đợi:* MIU88 Trắng M cần **29** (6 × 8 − 19). Tắt lại.
4. Chọn một SKU còn cần đặt → **Lên lệnh nhanh**. *Mong đợi:* trình soạn điền sẵn số lượng, SKU CẤP BÁCH có ưu tiên CẤP BÁCH; chưa lưu thì chưa có lệnh. Nhập xưởng và người đặt, lưu → mã `LSX-<hôm nay>-01`.
5. **Gối lệnh:** sửa LSX-DEMO-01, giảm MIU88 Đen M xuống 30, nhập lý do. *Mong đợi:* bị từ chối (dòng đã nhận 40).
6. Mở LSX-DEMO-01, nhận MIU88 Đen L số **35**, ghi nhận. *Mong đợi:* thông báo "Đã ghi nhận phiếu GR-…: 35 sản phẩm. Tồn kho không thay đổi."; lệnh "Đã giao vượt"; tồn và "đang về" ở Dự kiến **không đổi**.
7. **Dự kiến sản xuất:** chọn MIU88 Đen L → **Đối soát hàng đang về**. *Mong đợi:* xem trước 30 → 0; xác nhận.
8. Mở lại LSX-DEMO-01 → đảo phiếu vừa tạo, nhập lý do. *Mong đợi:* phiếu hiện đã đảo (không bị xóa), lệnh "Đã giao một phần".
9. **Nhập liệu hàng về** → phiếu mới, xưởng *Xưởng may Phú Thọ (demo)*, MIU88 Đen M **40** → **Tự động cộng dồn**. *Mong đợi:* 35 vào LSX-DEMO-03, còn 5 chưa phân bổ. Đánh dấu đã kiểm tra và đồng ý ghi phần chưa đối chiếu → xác nhận. (Nếu bước 4 bạn đã đặt MIU88 Đen M cho cùng xưởng thì phần dư sẽ vào lệnh đó.)
10. **Nhập hàng tự động:** dán JSON mẫu ở mục 3.7 (ngày hôm nay). *Mong đợi:* xem được ánh xạ; sau khi xác nhận có phiếu **nháp**, chưa lệnh nào đổi. Dán lại lần nữa và tạo → báo mã chứng từ đã có.
11. **Báo cáo hàng về.** *Mong đợi:* có phần đã đối chiếu và chưa đối chiếu (gồm 6 của phiếu demo và 5 ở bước 9).
12. **Lệnh đã xóa:** khôi phục LSX-DEMO-05 (nhập lý do). *Mong đợi:* trở lại danh sách; tạo lệnh mới với mã `lsx-demo-05` bị từ chối.
13. **Phân tích bán hàng.** *Mong đợi:* ma trận có số; mục cần đối soát có dòng combo và dòng hủy. Chọn "Chuyển sang dự báo" 2 ngày → tồn, vòng đời không đổi.
14. **BI** → KPI phòng Sản xuất có 6 chỉ số; cảnh báo gồm SKU cấp bách và hàng chưa đối chiếu.
15. **Phân quyền** [Chưa kiểm chứng trên giao diện; API đã test]: thủ kho nhận được hàng nhưng không thấy nút tạo/sửa lệnh; accountant chỉ xem; viewer không vào được phân hệ.
