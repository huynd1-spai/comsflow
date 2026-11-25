# Phân hệ 2 — Master Data / Nền tảng lõi

> Không có đặc tả riêng; thiết kế từ mindmap: "Sản phẩm & SKU; Kênh bán / Shop / Sàn; Kho / vị trí kho; Đối tác: KOC / Agency / NCC / DVVC; Tài khoản & phân quyền; Bảng giá vốn / phí / cấu hình — cung cấp dữ liệu chuẩn và cấu hình dùng chung cho tất cả các module."

## 1. Mục tiêu & phạm vi
Một nơi duy nhất khai báo **danh mục chuẩn** để các phân hệ khác dùng chung (đơn hàng, kho, marketing, sản xuất, tài chính).

| Mục mindmap | Đã làm | Ghi chú |
|---|---|---|
| Sản phẩm & SKU | Sản phẩm (mã, tên, danh mục, ĐVT, trạng thái) + nhiều SKU (mã, phân loại, giá niêm yết, barcode) | Có huy hiệu **trạng thái giá vốn** liên kết Tài chính |
| Kênh bán / Shop / Sàn | Danh sách shop theo kênh tiktok/shopee/retail/wholesale/internal/other | Mới là danh mục; chưa dùng để lọc đơn |
| Kho / vị trí kho | Kho + vị trí kho (kệ) | Dùng bởi Đơn sỉ, WMS, Tồn kho |
| Đối tác KOC / Agency / NCC / DVVC | Thêm loại **Khách sỉ** (cần cho đơn sỉ); trường riêng theo loại | Marketing/WMS/Sản xuất dùng lại |
| Tài khoản & phân quyền | Danh sách thành viên, đổi vai trò, gỡ, thêm theo email, ma trận quyền | 6 vai trò |
| Bảng giá vốn / phí / cấu hình | Trang tổng quan dẫn sang Tài chính (nơi sở hữu) + đếm dữ liệu | Không nhân đôi chức năng |

**Chưa làm:** nhập/xuất hàng loạt qua UI Master Data (có trong BI → Import/Export), lịch sử thay đổi từng bản ghi (chỉ có audit chung), mời thành viên bằng email thư (phải có tài khoản sẵn).

## 2. Màn hình
- **Sản phẩm & SKU** — tìm kiếm/lọc; thêm/sửa trong cửa sổ rộng có bảng SKU; xóa có xác nhận; thẻ **"Gợi ý từ đơn hàng"**: mã hàng xuất hiện trong đơn TikTok/Shopee đã nhập nhưng chưa có trong Master Data, bấm "Tạo sản phẩm".
- **Kênh bán / Shop / Sàn**, **Kho & vị trí kho** (thẻ kho + danh sách vị trí), **Đối tác** (tab theo loại; trường mở rộng: KOC → tài khoản TikTok + % hoa hồng; Agency → ghi chú hợp đồng; NCC → điều khoản thanh toán; DVVC → ghi chú dịch vụ).
- **Tài khoản & phân quyền** — bảng thành viên + chọn vai trò + huy hiệu quyền; thêm thành viên.
- **Giá vốn & cấu hình** — thẻ dẫn sang Tài chính (chỉ mở khi có quyền) + số liệu: số sản phẩm, sản phẩm chưa có giá vốn, shop, kho, đối tác theo loại.

## 3. Logic nghiệp vụ
**Mã (code):** tự viết hoa, chỉ gồm chữ/số và `. _ - /`, tối đa 60 ký tự (`bad code!` bị từ chối). `miu25` → `MIU25`. Mã duy nhất trong workspace; trùng → 409 "bị trùng mã trong workspace".
**SKU:** mã SKU duy nhất toàn workspace (một SKU không thể thuộc hai sản phẩm); không lặp trong cùng sản phẩm.
**Trạng thái giá vốn của sản phẩm** (đọc Tài chính, chỉ đọc):
`Cấu trúc theo phân loại` nếu có cấu trúc giá vốn cho `cost_parent_code` (mặc định = mã sản phẩm) → ngược lại `Giá đơn` nếu có giá 1 áo → ngược lại `Chưa có giá vốn`.
**Xóa an toàn:** đối tác hoặc kho đang gắn với đơn hàng **không xóa được** (409, gợi ý chuyển "Ngừng dùng"). Marketing còn thêm chốt ở tầng ORM cho đối tác đang có booking.
**Sửa sản phẩm/kho** giữ nguyên mã SKU/vị trí cũ: hệ thống xóa con rồi tạo lại trong cùng một giao dịch (đã sửa lỗi 409 sai).
**Tạo từ mã đơn:** `POST /master/products/from-codes` chỉ tạo các mã hợp lệ chưa tồn tại (bỏ qua trùng/sai định dạng), idempotent.

**Vai trò (6):** owner, admin, manager, accountant, warehouse, viewer.
- Mọi thành viên **đọc** Master Data; **ghi**: owner/admin/manager.
- Chỉ **Owner** được cấp hoặc đổi vai trò Owner; workspace luôn còn ≥ 1 Owner; không gỡ Owner, không tự gỡ chính mình.
- Admin **không** thể nâng ai thành Owner hay hạ Owner (đã vá lỗ hổng qua endpoint thêm thành viên).
- Quyền các phân hệ lấy từ một bảng duy nhất `MODULE_ACCESS` (xem README gốc) và đến giao diện qua `/auth/me → can.modules`.

## 4. Dữ liệu
`products`, `product_skus` (unique workspace+mã), `shops`, `warehouses`, `warehouse_locations` (unique kho+mã), `partners` (loại koc/agency/supplier/carrier/customer, trường `extra` JSONB), `members` (vai trò), `audit_logs`.

## 5. API (`/api/master`)
| Endpoint | Quyền |
|---|---|
| `GET /products`, `/shops`, `/warehouses`, `/partners`, `/members` | mọi thành viên |
| `POST/PUT/DELETE /products`, `/shops`, `/warehouses`, `/partners`; `POST /products/from-codes` | owner/admin/manager |
| `PUT /members/{user_id}`, `DELETE /members/{user_id}` | owner/admin (+ luật Owner ở trên) |
| `POST /api/auth/workspaces/{id}/members` (thêm theo email, tài khoản phải tồn tại) | owner/admin |

## 6. Liên kết phân hệ khác
Orders (gợi ý mã chưa khai báo, chọn khách/kho cho đơn sỉ) · WMS (kho, DVVC + tiền tố mã vận đơn lưu ở `partner.extra.tracking_prefixes`) · Marketing (KOC/Agency là Partner) · Returns/Production (kho, sản phẩm, NCC) · Tài chính (liên kết cấu trúc giá vốn) · BI (xuất/nhập CSV danh mục).

## 7. Kiểm thử
`tests/test_master_orders.py`: ma trận vai trò, quản lý thành viên (Owner cuối, Admin không cấp Owner), CRUD sản phẩm, trùng mã/SKU, trạng thái giá vốn, định dạng mã, đối tác/kho (trùng, chặn xóa khi đang dùng), sửa sản phẩm/kho giữ nguyên mã con, cô lập giữa workspace.

## 8. Giả định cần duyệt
- Thêm loại đối tác **Khách sỉ** ngoài danh sách mindmap.
- `shop` hiện chỉ là danh mục tham chiếu.
- Mã tối đa 60 ký tự, ký tự hạn chế như trên.

## 9. Giới hạn
Không có lịch sử thay đổi theo từng bản ghi; danh sách sản phẩm/đối tác giới hạn 1.000 dòng/lần (chưa phân trang); xóa sản phẩm/shop **không** kiểm tra đơn cũ còn tham chiếu mã đó (đơn lưu mã dạng chữ, không khóa ngoại).

## 10. Kịch bản test thủ công
1. Master Data → **Sản phẩm & SKU**: thấy MIU25 (3 SKU, "Cấu trúc theo phân loại"), MIU88 ("Giá đơn").
2. Thêm sản phẩm mã `test 01!` → báo lỗi định dạng; mã `tst-01` → lưu thành `TST-01`; thêm lại `tst-01` → "bị trùng mã".
3. Sửa MIU25 không đổi gì rồi lưu → thành công (trước đây lỗi 409), SKU còn nguyên.
4. Thêm SKU `MIU25-SET` vào sản phẩm khác → bị từ chối (SKU thuộc sản phẩm khác).
5. **Kho** → "Kho Hà Nội" có 3 vị trí (A1, A2, RET); thêm vị trí trùng `a1` → báo trùng.
6. **Đối tác** → tab KOC: "KOC Linh Beauty" có @linhbeauty, hoa hồng 10%. Thử xóa "Đại lý An" (đang có đơn sỉ) → 409 gợi ý "Ngừng dùng".
7. **Tài khoản** → thêm email chưa có tài khoản → báo "chưa có tài khoản". Tạo một tài khoản mới ở màn đăng ký, rồi thêm với vai trò `warehouse` → đăng nhập tài khoản đó: chỉ thấy các phân hệ được phép (Kho vận, Hàng hoàn, Sản xuất xem…); Tài chính bị khóa.
8. Đổi vai trò Owner duy nhất xuống Admin → bị chặn "phải còn ít nhất một Owner".
9. **Giá vốn & cấu hình** → các thẻ Tài chính mở được với Owner; số "sản phẩm chưa có giá vốn" khớp với danh sách.
