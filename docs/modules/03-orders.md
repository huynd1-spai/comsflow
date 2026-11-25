# Phân hệ 3 — Đơn hàng & Bán hàng đa kênh

> Không có đặc tả riêng; thiết kế từ mindmap: "TikTok Shop; Shopee; Bán lẻ / đơn thủ công; Đơn sỉ / đơn nội bộ; Đồng bộ đơn hàng, trạng thái, doanh thu."

## 1. Mục tiêu & phạm vi
Một cái nhìn **hợp nhất** về đơn của mọi kênh, cộng thêm nơi lập **đơn sỉ** và **đơn nội bộ** (mẫu, gửi KOC, quà tặng).

| Mục mindmap | Đã làm |
|---|---|
| TikTok Shop, Shopee | Đơn **đồng bộ từ file đã nhập** ở Tài chính → Trung tâm dữ liệu (không có API sàn) |
| Bán lẻ / đơn thủ công | Hiển thị đơn bán lẻ (tạo/sửa vẫn ở Tài chính → Bán lẻ) |
| Đơn sỉ / đơn nội bộ | Tạo/sửa/xác nhận/hoàn thành/hủy, gắn khách hàng (đối tác), kho |
| Đồng bộ đơn, trạng thái, doanh thu | Trang tổng quan đồng bộ: số đơn, số lượng, doanh thu, phân bố trạng thái, thời điểm nhập file gần nhất |

**Chưa làm:** kết nối API TikTok/Shopee; đổi trạng thái đơn sàn (chỉ đọc); in phiếu giao hàng; đơn sỉ tính vào P&L Tài chính; giữ/trừ tồn khi lên đơn.

## 2. Màn hình
- **Đồng bộ & tổng quan** — thẻ tổng (số đơn, doanh thu, kênh có đơn, mã chưa có trong Master Data), thẻ riêng từng kênh (trạng thái, ngày đầu/cuối, nguồn đồng bộ = "qua file nhập" hay "nhập trực tiếp"), biểu đồ doanh thu theo kênh, thẻ "Chưa có trong Master Data" + nút tạo sản phẩm.
- **Danh sách đơn** — một bảng cho cả 5 kênh: lọc kênh/trạng thái/tìm kiếm, phân trang, tổng doanh thu bộ lọc, xuất CSV (trang hiện tại); bấm dòng xem chi tiết (đơn sàn: các dòng gốc trong file; bán lẻ/sỉ/nội bộ: dòng hàng + số tiền).
- **Đơn sỉ & nội bộ** — 2 tab; form tạo/sửa như đơn bán lẻ (đối tác, kho, mục đích, dòng hàng với giá vốn tự tra, giảm giá, phí, đã trả, xem trước tổng); nút chuyển trạng thái.

## 3. Logic nghiệp vụ

### 3.1 Danh sách hợp nhất (`services/orders.py`)
| Kênh | Nguồn | Trạng thái được suy ra |
|---|---|---|
| TikTok | các dòng `tiktokRows` gom theo `ID đơn hàng/điều chỉnh` | có dòng `Tổng doanh thu > 0` → **Hoàn thành** (nhãn "Chờ quyết toán"); không, nhưng có tiền hoàn âm → **Hoàn/trả**; còn lại → **Đã hủy/không tính** |
| Shopee | các dòng `shopeeRows` gom theo `Mã đơn hàng` | tên trạng thái chứa "Đã hủy/Cancel" → **Đã hủy**; có cột trả hàng/hoàn tiền (khác "không/chưa") → **Hoàn/trả**; "Hoàn thành" → **Hoàn thành**; còn lại → **Đang xử lý** |
| Bán lẻ | `retail_orders` | nháp/hoàn thành/đã hủy giữ nguyên |
| Sỉ, Nội bộ | `sales_orders` | nháp / đã xác nhận / hoàn thành / đã hủy |

**Doanh thu hiển thị** không tính đơn Nháp, Đã hủy, Hoàn/trả. Doanh thu Shopee bỏ dòng hủy; TikTok là tổng `Tổng doanh thu`. Đơn chỉ được liệt kê trong kỳ theo **ngày** của dòng đầu tiên.
**Mã chưa có trong Master Data:** mã sản phẩm (MIU/MAN) đọc từ tên sản phẩm của đơn TikTok/Shopee nhưng không trùng mã sản phẩm / SKU / mã cha giá vốn → hiện trong danh sách "chưa có", tạo nhanh được.

### 3.2 Đơn sỉ / nội bộ
- **Loại:** `wholesale` cần khách (chọn đối tác hoặc nhập tên); `internal` cần **mục đích** (đơn giá có thể = 0). Không đổi loại sau khi tạo.
- **Số đơn:** `SI-YYYYMMDD-###` (sỉ), `NB-YYYYMMDD-###` (nội bộ).
- **Tiền:** dùng chung engine bán lẻ (BR-04): giảm dòng/đơn, phí thu khách, chi phí, đã trả. Ví dụ (test): 10 set MIU25, giá 180.000, giảm 5%, thu khách 30.000 → 1.800.000 − 90.000 + 30.000 = **1.740.000**; giá vốn 10 × 115.000 = **1.150.000**.
- **Giá vốn:** dòng "tự động" chưa có giá được tra **một lần** lúc lưu từ cấu trúc/giá đơn; không tự làm mới sau đó. Nội bộ có thể nhập giá vốn tay (cần ghi chú nguồn).
- **Máy trạng thái (server ép buộc):**

| Từ | Sang |
|---|---|
| Nháp | Đã xác nhận, Đã hủy |
| Đã xác nhận | Hoàn thành (cần **mọi dòng có giá vốn**), về Nháp, Đã hủy |
| Hoàn thành | Đã hủy |
| Đã hủy | — (không chuyển) |

  Nhảy cóc (Nháp → Hoàn thành) → 409. Chỉ sửa được khi Nháp/Đã xác nhận; Hoàn thành/Đã hủy → 409 "Hủy đơn nếu cần làm lại". Chỉ **Nháp** được xóa. Hủy giữ lịch sử.
- **Xung đột:** sửa/đổi trạng thái kèm `version`; lệch → 409 kèm bản hiện tại.
- **Kiểm tra:** tiền đã trả ≤ tổng phải thanh toán; % giảm 0–100; số lượng nguyên 1…100.000; tối đa 100 dòng; đối tác/kho phải thuộc workspace.

## 4. Dữ liệu
`sales_orders` (+ `sales_order_lines`): số đơn duy nhất theo workspace, `order_type`, `partner_id`, `warehouse_id`, `purpose`, các số tiền (VND nguyên), `version`. Đơn sàn không có bảng riêng: đọc từ `fact_rows` (do Tài chính nhập).

## 5. API (`/api/orders`)
| Endpoint | Vai trò |
|---|---|
| `GET /summary`, `GET /` (lọc/phân trang), `GET /detail/{kênh}/{mã}` | owner/admin/manager/accountant |
| `GET /sales`, `GET /sales/{id}` | như trên |
| `POST/PUT/DELETE /sales`, `POST /sales/{id}/status` | owner/admin/manager |

## 6. Phân quyền
Đọc: owner, admin, manager, accountant. Ghi (đơn sỉ/nội bộ): owner, admin, manager. `warehouse` và `viewer` **không** thấy phân hệ này (đơn chứa dữ liệu khách).

## 7. Liên kết
- **Master Data:** đối tác (khách sỉ, KOC nhận mẫu), kho, sản phẩm; tạo nhanh sản phẩm từ mã chưa khai báo.
- **Tài chính:** nhập file đơn (nguồn TikTok/Shopee), tra giá vốn; đơn bán lẻ tạo ở Tài chính.
- **Marketing:** đơn mẫu cho KOC chính là đơn **nội bộ** (có liên kết booking).
- **WMS:** "Đối soát xuất kho" lấy đơn cần giao từ danh sách này.
- **Sản xuất:** "Đồng bộ xuất bán" lấy số lượng bán theo mã từ đơn (TikTok/Shopee/Bán lẻ/Sỉ đã xác nhận/Nội bộ).
- **BI:** KPI số đơn, doanh thu theo kênh, đơn nháp tồn đọng.

## 8. Kiểm thử
`tests/test_master_orders.py`: đồng bộ đơn TikTok từ file, mã chưa khai báo → tạo sản phẩm → hết cảnh báo, chi tiết đơn đã nhập, danh sách có cả bán lẻ + lọc, vòng đời đơn sỉ đầy đủ (xung đột phiên bản, khóa sau hoàn thành, hủy không tính doanh thu), điều kiện hoàn thành (thiếu giá vốn), đơn nội bộ cần mục đích, cô lập giữa workspace.

## 9. Giả định cần duyệt
- Cách suy ra trạng thái đơn TikTok từ file "Sẽ quyết toán" (file này không có trạng thái giao hàng thật).
- Doanh thu hợp nhất bỏ đơn Hoàn/trả; đơn nội bộ doanh thu thường = 0.
- Đơn sỉ **chưa** vào P&L; chưa trừ tồn khi xác nhận.

## 10. Giới hạn / chưa kiểm chứng
Danh sách tính toàn bộ dòng trong kỳ rồi cắt trang (nhanh với dữ liệu demo; chưa thử hàng trăm nghìn dòng). `/sales` giới hạn 500 đơn. Chưa kiểm chi tiết đơn bán lẻ trên giao diện ngoài các trang đã xem.

## 11. Kịch bản test thủ công
1. **Đơn hàng → Đồng bộ & tổng quan**: 5 kênh; TikTok/Shopee ghi "Đồng bộ qua file nhập" + giờ nhập gần nhất; "Mã chưa có trong Master Data" = 0.
2. **Danh sách đơn**: lọc kênh TikTok → các mã số; bấm một đơn → xem dòng gốc từ file. Gõ tên "Lan" vào tìm kiếm → thấy đơn bán lẻ; đổi trạng thái lọc "Đã hủy" → rỗng.
3. Master Data → xóa sản phẩm MIU99 → quay lại tổng quan: MIU99 hiện trong "Chưa có trong Master Data" → bấm "Tạo sản phẩm" → biến mất.
4. **Đơn sỉ & nội bộ** → Đơn sỉ: tạo đơn cho "Đại lý An", kho Hà Nội, 10 × MIU25 "Set bộ", giá 180.000, giảm 5%, phí thu khách 30.000 → lưu Nháp: doanh thu **1.740.000**, giá vốn **1.150.000**.
5. Bấm "Hoàn thành" ngay khi đang Nháp → không có nút / bị từ chối (phải "Xác nhận" trước). Xác nhận → Hoàn thành → thử sửa → bị khóa; thử Xóa → từ chối; Hủy → trạng thái "Đã hủy", doanh thu kênh Sỉ không tính đơn này.
6. Tạo đơn với mã `NOCOST` + giá vốn trống → lưu Nháp được; Xác nhận được; Hoàn thành → báo thiếu giá vốn.
7. **Đơn nội bộ**: thiếu mục đích → báo lỗi; mục đích "Gửi mẫu cho KOC", giá 0, giá vốn tay 30.000 (ghi chú "mẫu") → doanh thu 0, giá vốn = 2 × 30.000.
8. Mở đơn ở hai tab, lưu tab 1 rồi tab 2 → tab 2 báo "đơn đã được thay đổi ở nơi khác".
9. Đăng nhập tài khoản `warehouse` → không thấy phân hệ Đơn hàng.
