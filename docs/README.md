# COMS-FLOW ERP — Tài liệu báo cáo phân hệ

Tài liệu này mô tả **đã làm gì, logic ra sao, cách test** cho từng phân hệ. Mỗi file có cùng cấu trúc 11 mục:
mục tiêu & phạm vi · màn hình · logic nghiệp vụ · dữ liệu · API · phân quyền · liên kết phân hệ · kiểm thử · giả định cần duyệt · giới hạn · **kịch bản test thủ công**.

| # | Phân hệ | Tài liệu | Cơ sở thiết kế |
|---|---|---|---|
| 1 | Tài chính / P&L ERP | [modules/01-finance.md](modules/01-finance.md) | PRD/SRS V1.8.0 + source gốc (có đặc tả chính thức) |
| 2 | Master Data | [modules/02-master-data.md](modules/02-master-data.md) | mindmap |
| 3 | Đơn hàng & Bán hàng đa kênh | [modules/03-orders.md](modules/03-orders.md) | mindmap |
| 4 | Kho vận / WMS | [modules/04-wms.md](modules/04-wms.md) | ứng dụng kho đội đang dùng (còn mặc định chờ duyệt) |
| 5 | Marketing / KOC Hub | [modules/05-marketing.md](modules/05-marketing.md) | KOC Hub V3.12 đội đang dùng (còn mặc định chờ duyệt) |
| 6 | Hàng hoàn / Reverse Ops | [modules/06-returns.md](modules/06-returns.md) | ứng dụng kho đội đang dùng (còn mặc định chờ duyệt) |
| 7 | Quản lý sản xuất | [modules/07-production.md](modules/07-production.md) | bộ slide đặc tả Sản xuất 28/11/2026 (còn mặc định chờ duyệt) |
| 8 | BI / Dashboard & Quản trị | [modules/08-bi.md](modules/08-bi.md) | mindmap |

> **Lưu ý quan trọng.** Tài chính theo đặc tả chính thức. Kho, Hàng hoàn và KOC theo logic đọc từ mã của ứng dụng đội đang dùng; Sản xuất theo bộ slide đặc tả 28/11/2026 (chỗ slide không nói khác vẫn giữ quy tắc của ứng dụng đội đang dùng); chỗ phải tự quyết được ghi là **mặc định, chưa được duyệt** trong tài liệu từng phân hệ, và **chưa phần nhập file nào được thử bằng file thật**. Master Data, Đơn hàng và BI vẫn là đề xuất từ mindmap.

## 0. Điều hướng: mỗi phân hệ một tab
- Trang chính (`/`) là bộ chọn phân hệ; mỗi phân hệ mở ở **tab trình duyệt mới** và sidebar chỉ hiện chức năng của phân hệ đó.
- Liên kết sang phân hệ khác nằm **dưới chức năng liên quan** (khai báo tại `RELATED` trong `frontend/src/lib/apps.ts`). Bấm vào thì vẫn ở tab cũ, sidebar có nút **← Quay lại …** (`frontend/src/lib/tab.ts`).
- Đăng nhập dùng chung mọi tab (đăng xuất áp dụng cho tất cả); workspace đang chọn tính **riêng từng tab**.

## 1. Kiến trúc tổng thể

```
React 19 + Vite (frontend)  ──/api──▶  FastAPI (backend)  ──▶  PostgreSQL 16
   Tailwind, TanStack Query              engines/  (công thức thuần, test không cần DB)
                                         services/ (nối DB + engine)
                                         routers/  (HTTP + phân quyền)
```
- **Engine thuần** (`backend/app/engines`): công thức/quy tắc (P&L, giá vốn, máy trạng thái, dự báo…) không đụng DB → test bằng số tính tay.
- **Mọi bảng đều có `workspace_id`** (đa tenant); mọi truy vấn lọc theo workspace và kiểm tra quyền sở hữu id.
- **Xác thực:** JWT; quyền lấy từ bảng thành viên **ở mỗi request** (không tin vai trò cache ở client).
- **Chống ghi đè:** bản ghi sửa được có `version`; lệch → HTTP 409 kèm bản hiện tại.
- **Không xóa lịch sử:** đơn/phiếu được *hủy/void* (giữ vết), chỉ bản **nháp** mới xóa được; mọi thao tác ghi đều vào `audit_logs`.
- **Ràng buộc ở tầng DB:** trigger chặn sửa/xóa báo cáo đã khóa; trigger chặn ghi lại dữ liệu của file nhập đã xóa; ràng buộc unique cho mã.

## 2. Luồng dữ liệu giữa các phân hệ

```
Master Data (sản phẩm, SKU, kho, đối tác, vai trò)  ─────────────── dùng chung cho tất cả
      │
Marketing/KOC ──booking, đơn mẫu(nội bộ)──▶ Đơn hàng ◀── file TikTok/Shopee (Tài chính → Trung tâm dữ liệu)
                                              │
                                              ▼
                      Kho vận/WMS (quét, bàn giao, đối soát xuất kho)
                                              │
                                              ▼
                      Hàng hoàn (nhận, kiểm, nhập lại kho, khiếu nại ĐVVC) ──┐
                                                                             ▼
Sản xuất (mẫu, lệnh, hàng về, QC: không ghi sổ kho)    Sổ tồn kho dùng chung (stock_movements)
                                              │
Tài chính (P&L, chi phí, giá vốn)  (Sản xuất không ghi sang; đơn giá nhập chỉ là tùy chọn)
                                              │
                           BI (gom KPI + cảnh báo của mọi phân hệ, audit, export, API)
```
- **Sổ tồn kho (`stock_movements`)** là nguồn tồn duy nhất: Sản xuất **không** ghi (tồn dùng để dự kiến là tồn khai báo theo mã–màu–size), Hàng hoàn ghi nhập lại (`return_restock`), "Đồng bộ xuất bán" ghi xuất (`sale`), điều chỉnh tay (`adjust`). Tồn = tổng các dòng.
- **Cơ chế KPI cho BI:** mỗi phân hệ có file `services/<tên>_kpis.py` trả về danh sách KPI + cảnh báo; BI tự gom (lỗi của một phân hệ không làm hỏng dashboard). Quy ước: `pct` là điểm phần trăm 0–100.

## 3. Phân quyền theo vai trò

| Vai trò | Tài chính | Master Data | Đơn hàng | WMS | Marketing | Hàng hoàn | Sản xuất | BI |
|---|---|---|---|---|---|---|---|---|
| owner / admin | sửa | sửa | sửa | sửa | sửa | sửa | sửa | sửa (cấu hình) |
| manager | – | sửa | sửa | sửa | sửa | sửa | sửa | xem |
| accountant | – | xem | xem | xem | xem | xem | xem | xem |
| warehouse | – | xem | – | sửa | – | sửa | xem + nhận hàng, xử lý hàng lỗi | – |
| viewer | – | xem | – | – | – | – | – | – |

Quyền cấp phân hệ ở `backend/app/models.py → MODULE_ACCESS`; Kho, Hàng hoàn và Sản xuất giới hạn thêm theo từng thao tác trong router của chúng (xem mục phân quyền ở tài liệu 4, 6, 7); riêng Sản xuất cấp được nhiều quyền cho từng người (cột trên chỉ là mặc định; quyền ghi kết quả QC của manager phải cấp riêng). Chỉ Owner cấp/đổi vai trò Owner; luôn còn ≥ 1 Owner.

## 4. Chạy & test

```bash
cd backend && uv run python scripts/dev_db.py          # Postgres nhúng (hoặc docker compose up -d db)
cd backend && uv run uvicorn app.main:app --reload     # API  http://127.0.0.1:8000  (/docs)
cd frontend && npm run dev                             # UI   http://localhost:5173
# dữ liệu demo (chạy lần lượt, idempotent; script đăng ký tài khoản demo nên API phải bật ALLOW_REGISTER):
cd backend && for s in demo wms marketing returns production bi; do uv run python scripts/seed_$s.py; done
```
Đăng nhập demo: `demo@example.com` / `demo-pass-123`. Test tự động: `cd backend && uv run pytest` (505 test đạt ngày 26/11/2026, cần `TEST_DATABASE_URL`).

**Để test theo vai trò:** Master Data → Tài khoản & phân quyền → thêm thành viên (người đó phải đăng ký tài khoản trước ở màn hình đăng nhập), chọn vai trò, đăng nhập bằng tài khoản đó và kiểm tra menu/nút.

## 5. Thứ tự test thủ công khuyến nghị
1. Tài chính (kịch bản mục 11 của tài liệu 1) → Master Data → Đơn hàng.
2. WMS: mở ca → quét (thử cả mã chưa có trong dữ liệu) → nhập file có mã đó → đối soát → bàn giao.
3. Hàng hoàn: nhận → kiểm → nhập lại kho (kiểm tra Sản xuất → Sổ kho ERP tăng).
4. Sản xuất (kịch bản mục 11 của tài liệu 7): chốt mẫu → lập và xác nhận lệnh → hàng về cộng dồn (tồn không đổi) → QC theo mẫu chốt → xử lý hàng lỗi (sửa, giao bù) → chốt lệnh → Tổng quan.
5. Marketing: hồ sơ KOC → booking → đơn mẫu → nạp Creator List → đối soát tài khoản → báo cáo chi phí.
6. BI: dashboard (đủ 5 phân hệ), KPI theo phòng ban, cảnh báo, audit log (thấy các thao tác vừa làm), export.

## 6. Việc cần chủ sản phẩm quyết định (tổng hợp)
- Duyệt các lựa chọn mặc định của Kho, Hàng hoàn, KOC, Sản xuất và quy tắc đề xuất của Master Data, Đơn hàng, BI (mục 9 từng tài liệu).
- Đơn mẫu KOC mới đang **mặc định tạo đơn xuất kho nội bộ** (app KOC đội dùng không trừ tồn): giữ hay tắt, tránh trừ tồn hai lần.
- Nhận hàng sản xuất không còn cộng sổ kho chung: tồn ở Hàng hoàn/BI lấy từ nguồn nào.
- Đơn sỉ/nội bộ có vào P&L Tài chính không, thuộc kênh nào.
- Tồn kho xuất bán: hiện cập nhật bằng "Đồng bộ xuất bán" thủ công.
- Chuẩn tên cột file TikTok/Shopee/TikTok Data Center: các bộ nhập đang đoán alias — cần thử bằng **file xuất thật**.
- Thêm **Alembic** (migration) trước khi dùng thật: hiện bảng mới tự tạo khi khởi động nhưng cột đổi ở bảng cũ không tự cập nhật.
- `docker-compose.yml` chưa từng được chạy thử (Docker Desktop không khởi động trong lúc xây dựng).

## 7. Lỗi / điểm yếu đã biết (do các agent ghi nhận khi viết tài liệu — chưa sửa)

> Các dòng WMS, Hàng hoàn và Marketing dưới đây được ghi **trước đợt viết lại theo app đội đang dùng** và chưa được kiểm lại. Giới hạn hiện tại của ba phân hệ này nằm ở mục giới hạn trong tài liệu 4, 5, 6.

Mức ưu tiên đề xuất: **Cao** = nên sửa trước khi dùng thật; **TB**; **Thấp**.

| Phân hệ | Mức | Vấn đề |
|---|---|---|
| BI | Cao | `GET /bi/kpi/targets` chỉ ẩn mục tiêu của phòng ban "Tài chính" với vai trò không có quyền Tài chính; KPI tài chính đặt dưới phòng ban khác vẫn lộ cho manager/accountant (scorecard thì lọc đúng). |
| BI | TB | API công khai: giới hạn "xác thực sai" tính theo địa chỉ IP trước khi xác thực — sau reverse proxy, vài key sai có thể khóa cả key đúng (429). |
| BI | TB | `audit_logs` chưa có trigger chống sửa trong DB (chỉ ứng dụng không cho sửa). Giao diện đã ghi rõ không chống giả mạo. |
| BI | Thấp | Ranh giới "kỳ trước" dùng giờ server thay vì UTC+7 quanh nửa đêm; thẻ doanh thu theo kênh không gồm kênh Nội bộ nên có thể không cộng đủ tổng. |
| Marketing | TB | Cho phép lên lịch khoản thanh toán *lớn hơn* số còn nợ (chỉ cảnh báo khi đánh dấu đã trả); khoản `refund` quá hạn hiện "Quá hạn" ở danh sách nhưng không tính ở KPI/cảnh báo. |
| Marketing / BI | TB | KPI `marketing.roi`, `marketing.on_time_rate` trả 0 khi chưa có dữ liệu (registry chưa có giá trị null) nên dashboard hiện 0 thay vì "Chưa có dữ liệu". |
| WMS | TB | Ngăn chi tiết vận đơn: lưu ghi chú luôn gửi `carrier_id` → vận đơn đã vào bàn giao bị 409; vận đơn chỉ có tên ĐVVC dạng chữ bị mất tên; lưu cũng ghi đè cả `order_ref` và `order_number` bằng một giá trị. |
| WMS | Thấp | Thông báo "tạo mới" luôn ghi "(chưa gắn đơn hàng)" kể cả khi đã nhập mã đơn. |
| Hàng hoàn | TB | Giao diện không cho khiếu nại kiện còn ở trạng thái "dự kiến" (kiện thất lạc chưa về) dù API cho phép; số hồ sơ `RT-…` dựa trên đếm nên tạo đồng thời có thể đụng số (chỉ đường quét có thử lại); không kiểm trùng khi sửa số đơn. |
| Hàng hoàn | Thấp | Ngưỡng cảnh báo (7 ngày quá hạn, 2 ngày tồn kiểm, 15% tỷ lệ hoàn, tối thiểu 10 đơn vị bán) viết cứng, chưa cấu hình được. |
| Sản xuất | TB | Hàng chưa đối chiếu chưa gắn lại được vào lệnh (vẫn QC được qua duyệt chuẩn); phiếu nháp chưa xóa được; chưa thử với file TikTok, file tồn thật; chưa đo hiệu năng với dữ liệu lớn; chưa diễn tập sao lưu/khôi phục trước khi nâng cấp (tài liệu 7, mục 10). |
| Tồn kho (dùng chung) | TB | Các dòng "xuất bán" đồng bộ không có kho, nên xem tồn **theo kho** sẽ cao hơn thực tế (tổng tồn thì đúng); nhập lại kho từ Hàng hoàn không chọn kho cũng vậy. |
| Dùng chung | Đã sửa | Đọc số `30.000`/`30,000` bị hiểu là 30 (đã sửa trong `parse_num` + test); ngày sai ở `/inventory/movements` trả 500 (đã trả 422). |
