# Phân hệ 1 — Tài chính / P&L ERP

> Nguồn đặc tả: PRD/SRS V1.8.0 (`ComsFlow_PRD_SRS_V180.zip`) và source gốc trên Drive (engine TikTok, Shopee, SQL 001/002).
> Đây là phân hệ duy nhất có đặc tả chính thức; công thức được port từ engine gốc và có test đối chiếu theo các ca nghiệm thu AC của SRS.

## 1. Mục tiêu & phạm vi

Giúp Owner/Admin biết **doanh thu, giá vốn, quảng cáo, phí và lợi nhuận** của ComsFlow/ComsMiu trên 3 kênh: TikTok Shop, Shopee, Bán lẻ — tính theo kỳ, theo ngày, theo mã sản phẩm — và không cộng trùng khi các file sàn chồng kỳ.

| Mục mindmap / PRD | Đã làm | Trang |
|---|---|---|
| Doanh thu đa sàn, Ads/ngân sách, giá vốn/combo, chi phí vận hành, lợi nhuận | P&L TikTok, Shopee, Bán lẻ; so sánh 3 kênh | Tổng quan, P&L TikTok/Shopee, Bán lẻ |
| Giá vốn theo đơn vị bán (set, áo lẻ, quần lẻ, combo) | Cấu trúc giá vốn theo phân loại + bảng giá đơn | Giá vốn & SKU |
| Công nợ nhà cung cấp, chi phí bổ sung | Định phí/biến phí, VAT, phân bổ kênh (không có sổ công nợ NCC) | Chi phí |
| Lợi nhuận theo ngày / kênh / SKU | Bảng theo ngày (TikTok, Shopee), theo mã (Shopee, Bán lẻ) | các trang P&L |
| Dashboard / xuất báo cáo | Tổng quan + báo cáo lưu phiên bản + khóa | Tổng quan, Báo cáo đã lưu |
| Đối soát sàn / ngân hàng | Khớp payout ↔ ngân hàng (cơ bản) | Đối soát |
| Dòng tiền, ngân sách, mục tiêu | Sổ thu chi nhập tay, ngân sách tháng, mục tiêu | Dòng tiền & kế hoạch |

**Không làm (đúng theo SRS):** lấy đơn tự động qua API sàn, kế toán kép, hoá đơn thuế, hoàn tiền một phần của Bán lẻ, "mất hàng dự phòng", phân quyền chi tiết hơn Owner/Admin.
**Chưa làm thêm so với SRS:** nhánh Shopee "báo cáo đã xử lý" (FR-SP-02 nhánh 2), bộ đọc file TikTok đã quyết toán/trả hàng, sao lưu/khôi phục JSON phía người dùng, Alembic.

## 2. Màn hình & chức năng

| Trang | Người dùng làm gì |
|---|---|
| **Tổng quan** | Chọn kỳ trên thanh trên cùng → xem 4 thẻ KPI (GMV, giá vốn, ADS + chi phí bổ sung, lợi nhuận điều chỉnh), bảng so sánh 3 kênh, biểu đồ cơ cấu, cảnh báo. Kênh thiếu dữ liệu có nhãn "Thiếu dữ liệu" — lợi nhuận **không** được trình bày như số chốt. |
| **P&L TikTok** | Xem lợi nhuận tạm tính theo ngày (cột = ngày, có cột Tổng), sửa giả định (tỷ lệ hoàn, TSP, VAT ADS, thuế, nguồn ADS), xem bảng kiểm tra giá vốn theo mã, và **bù ngày thiếu** bằng nhập tay. |
| **P&L Shopee** | Xem lợi nhuận tạm tính từ Order.all + ADS, khối chất lượng dữ liệu (ADS đủ/chồng kỳ, đơn thiếu giá vốn, combo cần xem), bảng theo ngày/mã/đơn. |
| **Bán lẻ** | KPI kỳ ở đầu trang (không đổi theo ô tìm kiếm), danh sách đơn, tạo/sửa đơn nhiều dòng, hủy, xóa nháp, xuất CSV. |
| **Trung tâm dữ liệu** | Chọn loại file → xem trước → xác nhận → ghi nhận; xem lịch sử, xóa file (gõ `XOA`), xem độ phủ ngày. |
| **Giá vốn & SKU** | Bảng giá đơn (1 áo / mã) và cấu trúc theo phân loại; có ô "Thử khớp SKU". |
| **Chi phí** | Tạo định phí/biến phí, duyệt/bỏ duyệt, xem phân bổ theo kênh trong kỳ. |
| **Báo cáo đã lưu** | Lưu bản chụp P&L (phiên bản tăng dần), khóa, xóa bản chưa khóa. |
| **Dòng tiền & kế hoạch** | Sổ thu chi, ngân sách theo tháng/danh mục, mục tiêu doanh thu/lợi nhuận có thanh tiến độ. |
| **Đối soát** | Khớp rút tiền (payout) với sao kê ngân hàng theo số tiền ± 3 ngày. |
| **Cảnh báo** | Gom cảnh báo dữ liệu, lỗ, chi phí chưa phân bổ, vượt ngân sách, đơn nháp quá hạn. |
| **Thiết lập** | Tham số TikTok/Shopee/chia chi phí; thêm thành viên workspace. |

## 3. Logic nghiệp vụ

### 3.1 Nguyên tắc bất biến (INV)
- **INV-01** thêm kênh/trường mới không tự xóa hoặc chuyển dữ liệu cũ.
- **INV-02** không tự đổi công thức P&L chuẩn.
- **INV-03** chi phí "all" cũ chỉ áp TikTok + Shopee; Bán lẻ chỉ nhận phần được cấu hình rõ.
- **INV-04** GMV, "sẽ quyết toán", "đã quyết toán", tiền rút, tiền ngân hàng là các số **khác nhau**, không thay thế nhau.

### 3.2 Công thức TikTok (BR-01)
Ký hiệu: G = GMV, S = sẽ quyết toán, C = giá vốn gốc, r = tỷ lệ hoàn, o = TSP, A = ADS gốc, v = VAT ADS, T = thuế TNDN tăng thêm.

```
ADS thực        = A × (1 + v)
GMV sau hoàn    = G × (1 − r)          Sẽ QT sau hoàn = S × (1 − r)      COGS sau hoàn = C × (1 − r)
TSP             = GMV sau hoàn × o
LN thực tế (sau hoàn) = Sẽ QT sau hoàn − COGS sau hoàn − ADS thực − TSP − (T nếu taxTreatment = reserve)
LN dự phòng thuế      = Sẽ QT sau hoàn − COGS sau hoàn − ADS thực − TSP − T   (chỉ số riêng, không trừ T hai lần)
```
Ví dụ (test `test_br01_formulas`): G=1.000, S=800, C=300, r=10%, TSP 2%, VAT ADS 10%, ADS gốc 10.000 → ADS thực 11.000; GMV sau hoàn 900; TSP 18; LN sau hoàn = 720 − 270 − 11.000 − 18.
**Thuế TNDN tăng thêm:** 0,5% trên "cơ sở phí" (phí giao dịch + hoa hồng + xử lý đơn + vận chuyển + điều chỉnh), chia 1,1 nếu phí đã gồm VAT; chỉ áp từ ngày **29/09/2026** (phạm vi `auto`), hoặc `all`/`off`.
**Đọc file "Sẽ quyết toán":** dòng có `Tổng doanh thu > 0` là dòng tính doanh thu; dòng ≤ 0 là hoàn/hủy. Số áo = số lượng × số áo đọc từ tên SKU ("2 Áo", "Combo 3"…). SKU nghi là combo nhưng không đọc được số áo → cảnh báo, không đoán.

### 3.3 Bù ngày TikTok bằng nhập tay (BR-09)
- Mỗi ngày có tối đa 1 bản nhập tay (GMV, sẽ QT, **tổng** giá vốn của ngày, ADS, số áo, số đơn, cơ sở phí, nguồn ghi chú bắt buộc).
- Bản **đang bật thay toàn bộ** dữ liệu tự động của chính ngày đó (kể cả file nhập sau); tắt đi thì dùng lại dữ liệu tự động. File gốc không bị xóa.
- "ADS nhập tay đã nằm trong tổng nguồn" = `ads_in_file_total`: số này bị **trừ khỏi pool** ADS trước khi chia cho các ngày tự động → không trừ quảng cáo hai lần (AC-15). Ví dụ: pool 1.000, ngày nhập tay 400 đã nằm trong file → các ngày tự động chia 600.

### 3.4 Công thức Shopee (BR-02)
- Gom theo mã đơn; phí cấp đơn lặp trên nhiều dòng SKU chỉ tính **một lần** (lấy max khác 0).
- `COGS hiệu lực = C0 − k·Cr − k·r·(C0 − Cr)`; `Doanh thu sau hoàn dự phòng = R·(1 − r)`; `Agency = cơ sở × tỷ lệ` (cơ sở `net-sales` hoặc `post-fees` chặn dưới 0).
- **ADS chỉ được trừ khi báo cáo ADS phủ đủ kỳ và không chồng kỳ**; nếu không, ADS dùng = 0 **kèm cảnh báo** — không bao giờ hiểu là chi phí thật bằng 0.
- Đơn hủy loại khỏi doanh thu; đơn có số lượng hoàn trừ phần hoàn.

### 3.5 Giá vốn theo đơn vị bán (BR-03)
Mỗi mã cha (MIU25, MIU68…) có danh sách phân loại; **một dòng chỉ được khớp đúng một quy tắc**, nếu không → "cần kiểm tra" (không tự chọn giá).
- `sale-unit`: giá của **cả đơn vị bán**. Set MIU25 = áo 49.000 + quần 66.000 = **115.000**; quần lẻ ×2 = **132.000**.
- `sku-shirts`: giá của **một áo**, nhân số áo đọc từ SKU rồi nhân số lượng **một lần**. MIU68 "2 Áo", mua 2 combo: 34.000 × 2 × 2 = **136.000**, 4 áo.
- Tên MIU68 cũ (chỉ màu/size, không có "cộc/dài tay", không có khóa) giữ giá lịch sử **34.000/áo**; tên lạ **không** kế thừa giá này. "Dài tay" đi theo cấu hình riêng (ví dụ 40.000 → combo 2 áo = 80.000).
- Số áo mâu thuẫn ("2 Áo … Combo 3") → cần kiểm tra.
- Cấu trúc bị chặn khi: trùng khóa, vòng lặp thành phần, từ khóa trùng giữa phân loại, `sku-shirts` kèm quần, giá ngoài (0; 100.000.000].

### 3.6 Bán lẻ (BR-04)
```
Tiền gốc dòng = SL × đơn giá          Giảm dòng = số tiền, hoặc làm tròn(gốc × %/100)
Tiền hàng sau dòng = Σ gốc − Σ giảm dòng
Giảm đơn = số tiền, hoặc làm tròn(tiền hàng sau dòng × %/100)
Doanh thu đơn = tiền hàng sau dòng − giảm đơn + phí vận chuyển thu khách
LN trước phân bổ = Doanh thu − COGS − (phí giao hàng thực chịu + chi khác)
Còn phải trả = max(0, Doanh thu − Đã trả)
```
**Ví dụ chuẩn (SRS 10.2, có trong demo):** dòng 1 — 1 set MIU25, giá 200.000, giảm 10%, vốn 115.000; dòng 2 — 2 combo MIU68 (2 áo), giá 100.000, giảm 10.000, vốn 68.000/combo; giảm đơn 5%; thu khách 20.000; giao hàng 25.000; chi khác 5.000; đã trả 100.000.
→ gốc 400.000, giảm dòng 30.000, giảm đơn 18.500, **doanh thu 371.500**, **COGS 251.000**, chi trực tiếp 30.000, **LN trước phân bổ 90.500**, **còn phải trả 271.500**. Thêm định phí Retail 50.000 + biến phí 2% (7.430) + đóng gói 1.000 → bổ sung 58.430 → **LN cuối 32.070**.
**Trạng thái:** Nháp (cho phép thiếu giá vốn) → Hoàn thành (chỉ khi mọi dòng có giá vốn) → Đã hủy (giữ lịch sử, không hoàn tiền). Chỉ đơn **Hoàn thành** vào P&L. Chỉ Nháp được xóa. Giá vốn **đóng băng** theo đơn: sửa bảng giá không đổi đơn cũ; muốn lấy giá mới phải bấm "Lấy lại giá hiện tại". Sửa đơn dùng số phiên bản — hai người sửa cùng lúc → báo xung đột 409, không ghi đè.

### 3.7 Chi phí bổ sung (BR-05..08)
- **Chỉ khoản "Đã duyệt" mới bị trừ.** Không nhập lại ADS, phí sàn, TSP, giá vốn đã nằm trong P&L gốc.
- **VAT (BR-06):** chỉ tách VAT khi *số nhập đã gồm VAT* **và** *đủ điều kiện khấu trừ*: 22.000 gồm VAT 10% → **20.000**. Không đánh dấu khấu trừ → giữ 22.000. Hệ thống không tự cộng VAT.
- **Định phí** theo ngày / một ngày / GMV / số đơn / số áo. Phân bổ theo ngày chia đều cho cả kỳ chi phí rồi lấy phần giao với kỳ xem. Nhiều kênh chỉ cho theo ngày/một ngày; tổng tỷ lệ ba kênh phải = 100%. Cần có **ngày kết thúc** (trừ "một ngày").
- **Biến phí %:** `max(0, GMV ngày) × tỷ lệ` cho từng kênh được chọn; ngày thiếu nguồn **không** bị coi là 0 (báo "một phần"). Ví dụ GMV 1.000.000, 2% → 20.000 trước tách VAT.
- Khoản cũ "all" không có tỷ lệ: TikTok/Shopee chia theo thiết lập (mặc định 50/50), **Bán lẻ = 0** (AC-16). Thiếu căn cứ phân bổ → liệt kê "chưa phân bổ", không chuyển sang kênh khác.

### 3.8 Nhập file (Trung tâm dữ liệu)
8 loại: TikTok "Sẽ quyết toán", ADS VIDEO, ADS LIVE, Shopee Order.all, Shopee ADS, và 3 loại đối soát (giao dịch quyết toán, rút tiền, sao kê).
- Luồng: **xem trước → xác nhận → ghi**. File ≤ 40 MiB, chỉ `.xlsx/.csv`, báo lỗi cụ thể (thiếu tiêu đề, mã đơn dạng khoa học `1.23E+17`…). TikTok bắt buộc tích "cột quyết toán là số ròng".
- **Trùng file** (cùng SHA-256) bị chặn. **Chồng khóa** (cùng đơn/SKU) thì *cập nhật*, không cộng thêm. Dòng thuộc file mới nhất tham chiếu file mới.
- **ADS theo kỳ:** bắt buộc nhập kỳ; kỳ trùng → thay thế; kỳ **chồng** kỳ khác → bắt xác nhận "thay thế nguồn chồng kỳ". LIVE chỉ có kỳ xuất → chia đều theo kỳ, kèm cảnh báo.
- **Xóa file:** gõ `XOA`; xóa các dòng *còn thuộc* file đó + file gốc; **giữ** dòng đã bị file mới thay, báo cáo đã lưu, chi phí tay. Giữ "dấu xóa" (tombstone): cơ sở dữ liệu từ chối ghi lại dữ liệu của upload đã xóa. Nếu xóa file gốc lỗi, hệ thống liệt kê "chờ dọn" và cho thử lại.

### 3.9 Báo cáo đã lưu (snapshot)
- Lưu = **đóng băng** số liệu + giả định tại thời điểm lưu; nhập thêm file/sửa đơn sau đó **không** đổi bản cũ; mỗi lần lưu cho cùng kênh/kỳ tăng `revision`.
- Trạng thái `provisional` (tạm tính) nếu còn thiếu nguồn. Khóa: Shopee/Bán lẻ/"tất cả" ở trạng thái tạm tính **không** khóa được; TikTok cần tick "tôi biết còn thiếu nguồn".
- Bản **đã khóa** không sửa/xóa được — chặn bằng **trigger PostgreSQL** (ngay cả khi ai đó gọi SQL trực tiếp).

### 3.10 Sổ thu chi, ngân sách, mục tiêu, đối soát
- Đơn bán lẻ, chi phí **không tự sinh** phiếu thu/chi; `paid_amount` chỉ là thông tin đơn.
- Đối soát: P&L tạm tính hay nhập tay **không** là bằng chứng tiền đã về; chỉ payout/ngân hàng thực mới xác nhận. Cơ chế khớp: cùng số tiền, lệch ≤ 3 ngày.

## 4. Dữ liệu chính
| Bảng | Vai trò |
|---|---|
| `fact_rows` | Dòng dữ liệu nhập từ sàn (JSONB), khóa tự nhiên `(workspace, channel, kind, key)`; mang `upload_id` |
| `imports`, `import_deletions` | Lịch sử file nhập; dấu xóa (tombstone) |
| `unit_costs`, `cost_structures` | Giá đơn 1 áo; cấu trúc phân loại (JSONB, version 1) |
| `retail_orders`, `retail_order_lines` | Đơn bán lẻ (giá vốn đóng băng theo dòng, `version` CAS) |
| `expenses` | Định phí/biến phí, trạng thái nháp/duyệt |
| `manual_pnl_days` | Ngày TikTok nhập tay |
| `snapshots` | Báo cáo đã lưu (trigger chặn sửa/xóa khi `closed`) |
| `cash_entries`, `budgets`, `goal_plans` | Sổ thu chi, ngân sách, mục tiêu |
| `settings`, `audit_logs` | Tham số theo workspace; nhật ký thao tác |

## 5. API (tất cả cần Owner/Admin, header `X-Workspace-Id`)
| Nhóm | Endpoint |
|---|---|
| P&L | `GET /api/pnl/overview`, `/pnl/tiktok`, `/pnl/shopee`, `/pnl/retail`; `GET/PUT/DELETE /pnl/manual-days` |
| Bán lẻ | `GET/POST /retail/orders`, `GET/PUT/DELETE /retail/orders/{id}`, `POST /retail/orders/{id}/cancel`, `GET /retail/summary`, `POST /retail/resolve-cost` (Owner/Admin/Manager) |
| Giá vốn | `GET/PUT/DELETE /costs/unit`, `GET/PUT/DELETE /costs/structures`, `POST /costs/validate`, `POST /costs/resolve` |
| Chi phí | `GET/POST /expenses`, `PUT/DELETE /expenses/{id}` |
| Nhập file | `GET /imports/kinds`, `POST /imports/preview`, `POST /imports/commit`, `GET /imports`, `GET /imports/coverage`, `DELETE /imports/{id}?confirm=XOA`, `POST /imports/deletions/{id}/retry-cleanup` |
| Báo cáo | `POST/GET /reports`, `GET /reports/{id}`, `POST /reports/{id}/close`, `DELETE /reports/{id}` |
| Khác | `/cashbook`, `/budgets`, `/goals`, `/alerts`, `/reconcile`, `GET /settings`, `PUT /settings/{nhóm}` |

## 6. Phân quyền
Chỉ **Owner và Admin** vào được Tài chính (kiểm lại vai trò từ cơ sở dữ liệu ở mỗi request, không tin cache). Vai trò khác nhận 403; riêng `POST /retail/resolve-cost` mở cho Manager để lập đơn sỉ/nội bộ.

## 7. Liên kết phân hệ khác
- **Đọc từ:** Master Data (tên sản phẩm, cấu trúc giá vốn liên kết mã); Orders/WMS/Returns/Production đọc ngược số liệu Tài chính qua BI.
- **BI** lấy KPI Tài chính (GMV, lợi nhuận, tỷ lệ ADS…) — chỉ hiển thị cho vai trò có quyền Tài chính.
- **Production** chỉ **gợi ý** cập nhật giá vốn từ giá nhập; không tự ghi vào bảng giá vốn.
- Đơn sỉ/nội bộ **chưa** vào P&L (cần chốt thuộc kênh nào).

## 8. Kiểm thử
`tests/test_variant_cost.py`, `test_retail.py`, `test_expenses.py`, `test_tiktok_shopee.py` (engine thuần, hand-computed) và `test_api.py` (API trên Postgres thật) — gồm các AC của SRS: AC-01…AC-06 (giá vốn), AC-07 (đơn mẫu 371.500), AC-08/09 (nháp, thiếu giá vốn), AC-11…AC-16 (biến phí, VAT, bù ngày, ADS pool, chi phí cũ), AC-17/18 (xóa file + tombstone), AC-19 (xung đột), AC-20 (báo cáo khóa chặn ở DB). Tổng toàn dự án hiện 384 test đạt.

## 9. Giả định cần chủ sản phẩm duyệt
1. Công thức port từ engine gốc; nếu bản đang chạy thật khác bản trong Drive thì số có thể lệch — cần chạy song song với file thật.
2. BR-07 (chia định phí theo GMV/đơn/áo khi kỳ chi phí dài hơn kỳ xem) mơ hồ; chọn: chia theo các ngày có nguồn rồi nhân tỷ lệ số ngày giao.
3. Khóa báo cáo tạm tính TikTok cần xác nhận tường minh (bản gốc không chặn).
4. Mã dạng MIU68 "tên cũ" nhận diện bằng danh sách màu/size; tên mới/lạ phải tự cấu hình.
5. Định phí theo ngày/GMV/đơn/áo bắt buộc có ngày kết thúc.

## 10. Giới hạn / chưa kiểm chứng
- Tên cột TikTok lấy từ engine gốc; tên cột file Shopee ADS/đối soát chưa thử với file thật.
- Chưa kiểm tra màn hình điện thoại bằng thiết bị thật; chưa thử tải lớn (≥ 100.000 dòng).
- Đối soát mới ở mức payout↔ngân hàng; chưa có đối soát giao dịch quyết toán từng đơn.
- File gốc lưu trên đĩa máy chủ (`backend/uploads/`), chưa có object storage.

## 11. Kịch bản test thủ công (dữ liệu demo)
Đăng nhập `demo@example.com` / `demo-pass-123` tại http://localhost:5173 → vào "Tài chính / P&L ERP".

1. **Tổng quan.** Kỳ "Tháng này". Kỳ vọng: 3 kênh; Bán lẻ GMV **371.500**; Shopee nhãn "Thiếu dữ liệu" (chưa có ADS); TikTok có ADS ≈ 2,3 triệu.
2. **Đơn bán lẻ chuẩn.** Bán lẻ → có sẵn đơn `BL-…-001` (Chị Lan): doanh thu 371.500, giá vốn 251.000, LN trước phân bổ 90.500, còn phải trả 271.500. Tạo đơn mới với đúng số liệu mục 3.6 → phải ra số y hệt.
3. **Thiếu giá vốn.** Tạo đơn mã `ABC999`, bấm "Hoàn thành" → bị từ chối ("thiếu giá vốn"); "Lưu nháp" → được. Đơn nháp **không** làm đổi KPI.
4. **Giá vốn đóng băng.** Giá vốn & SKU → sửa áo MIU25 từ 49.000 lên 90.000. Mở lại đơn chuẩn: giá vốn dòng 1 vẫn 115.000; bấm "Lấy lại giá hiện tại" → hiện 156.000. (Nhớ trả lại 49.000.)
5. **Thử khớp SKU.** Cấu trúc → MIU25 → "Thử khớp": `Lẻ Quần`, SL 2 → **132.000**; `Set bộ` SL 1 → **115.000**. MIU68: `Đen, M (<54kg)` → **34.000**; `2 Áo (Dài tay)` → **80.000**; `Cộc tay 2 Áo combo 3` → "cần kiểm tra".
6. **Xung đột.** Mở cùng một đơn nháp ở hai tab, lưu tab 1 rồi lưu tab 2 → tab 2 báo "đơn đã thay đổi ở nơi khác".
7. **P&L TikTok.** Có cảnh báo "Bản tạm tính". Ngày thứ 3 của tháng đã được bù tay (huy hiệu "Nhập tay"). Tắt bản nhập tay → ngày đó trở về trống/thiếu dữ liệu; bật lại → số trở lại.
8. **Chi phí.** Chi phí → có 3 khoản đã duyệt; "Phân bổ trong kỳ" hiện từng kênh. Bỏ duyệt "Thuê mặt bằng kho" → tổng phân bổ giảm đúng khoản đó. Tạo biến phí 2% doanh thu cho Bán lẻ: ngày chưa có đơn hiện "một phần", không phải 0.
9. **Nhập file.** Trung tâm dữ liệu: nhập lại cùng file `tiktok-…xlsx` → bị chặn trùng. Xóa một file (gõ `XOA`) → số dòng bị xóa hiển thị; báo cáo đã lưu vẫn còn.
10. **Báo cáo.** Báo cáo đã lưu → "Lưu phiên bản mới" (Bán lẻ) → trạng thái "Đã lưu" r1; thêm đơn bán lẻ, lưu lại → r2 và r1 **không đổi số**. Khóa r1 → thử xóa → bị từ chối. Với Shopee (tạm tính) → "Khóa" bị từ chối.
11. **Quyền.** Đăng nhập tài khoản Manager/Accountant (thêm ở Thiết lập hoặc Master Data → Tài khoản) → menu "Tài chính / P&L ERP" không còn mở được.
