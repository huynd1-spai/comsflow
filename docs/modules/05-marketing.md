# Phân hệ Marketing / KOC Hub

Tài liệu cho chủ sản phẩm kiểm thử tay. Từ đợt này, **luồng chính làm theo logic của ứng dụng team đang dùng (COMS-FLOW KOC HUB V3.12)**. Phần mình có thêm trước đó (chiến dịch có ngân sách, thanh toán, hoa hồng, số liệu theo video có xác minh) được giữ làm **tùy chọn** và không chặn luồng chính.

Code: `backend/app/{models_marketing.py, engines/marketing*, services/marketing*, routers/marketing.py, routers/marketing_reference.py}`, `frontend/src/{pages/marketing, components/marketing*}`. Test: `backend/tests/test_marketing*.py`.

## 1. Quyết định đang áp dụng (CHƯA được người dùng duyệt)

Đây là mặc định do bên điều phối đặt để triển khai, cần chủ sản phẩm xác nhận:

| Mã | Mặc định đang dùng |
|---|---|
| D1 | Giữ chiến dịch / thanh toán / xác minh video làm tùy chọn. Booking không cần chiến dịch; đổi trạng thái tự do |
| D2 | Số chính là **chi phí ghi nhận**; "đã trả" hiển thị bên cạnh |
| D3 | Phí Agency chỉ là chi phí ghi nhận, không vào công nợ hay thanh toán |
| D4 | Hoa hồng là tùy chọn, mặc định 0, không nằm trong công thức chi phí |
| D5 | Đơn mẫu và booking **đã hủy bị loại ở mọi báo cáo** |
| D6 | Giá vốn đơn mẫu tự điền từ bảng giá vốn, cho ghi đè theo từng SKU |
| D7 | Không thêm vai trò mới |
| D8 | File Creator List không bao giờ tạo KOC; import theo video giữ làm phụ |
| D10 | Báo cáo mặc định là kỳ có **ngày kết thúc mới nhất** (không phải lần nạp mới nhất) |
| D12 | Không chuyển dữ liệu thật từ hệ cũ |

## 2. Màn hình

| Menu | Nội dung |
|---|---|
| Tổng quan & hiệu quả | KOC (tổng/Shop/Agency), đơn mẫu, GMV và đơn Affiliate, KOC khớp, GMV theo 4 nhóm, top KOC, đơn mẫu mới, chất lượng dữ liệu. Tab tùy chọn: hiệu quả theo video và thanh toán |
| Shop và Agency | 4 nhóm trên cùng một báo cáo: GMV, đơn, mẫu, phí, chi phí ghi nhận, đã trả, GMV/chi phí, chi phí trên 1.000 ₫ GMV; 3 cách phân loại; xuất Excel |
| Danh sách KOC | Tab nguồn, tìm không dấu, lọc, sắp xếp, phân trang 50, chọn nhiều, sửa hàng loạt, nhập Excel, xuất Excel. Bấm tên mở **KOC 360** (5 thẻ; tab Tổng quan, Tài khoản, Booking, Hàng mẫu, GMV TikTok, Video/LIVE, Lịch sử) |
| Agency | Chi phí ghi nhận, KOC thuộc, nút "Hợp tác" (người liên hệ, phụ trách, trạng thái, phí tham chiếu, hợp đồng) |
| Booking & chiến dịch | Danh sách mọi booking. Tab tùy chọn: chiến dịch và ngân sách |
| Đơn hàng mẫu | Bộ lọc chung, 8 KPI, biểu đồ (thời gian, SKU, top KOC, tỉnh/thành), bảng theo đơn (chọn cột, đổi trạng thái tại dòng) hoặc theo KOC, tạo/sửa, gắn đơn có sẵn, lưu trữ, xuất Excel 3 sheet |
| Sản phẩm & SKU gửi mẫu | Sản phẩm cha → SKU con màu/size, tạo ma trận, giá vốn riêng, trạng thái SKU |
| Video / LIVE / Follow-up | Công việc có deadline, phụ trách. Tab tùy chọn: số liệu theo video |
| TikTok Data Center | Wizard Creator List 5 bước, lịch sử báo cáo, hoàn tác, xuất. Tab tùy chọn: file số liệu theo video |
| Đối soát tài khoản TikTok | Tài khoản chưa khớp theo GMV, liên kết KOC hoặc "Không phải KOC của mình", danh sách quyết định tay |
| Đối soát & thanh toán | (tùy chọn) công nợ, thanh toán, hoàn tiền, CSV |
| Ngân sách & chi phí | Báo cáo chi phí ghi nhận (cùng bộ lọc với Đơn hàng mẫu), xuất Excel 4 sheet. Tab tùy chọn: ngân sách chiến dịch |
| Hiệu suất nhân viên booking | Theo người phụ trách của booking |

## 3. Hồ sơ KOC

- Trường: tên*, TikTok username*, nguồn `SHOP/AGENCY/ORGANIC`, agency, phụ trách, trạng thái (`Mới`, `Đang liên hệ`, `Đang hợp tác`, `Tạm dừng`), followers, SĐT, email, tỉnh/thành, link TikTok, người liên hệ, ghi chú.
- KOC vẫn là đối tác loại KOC của Dữ liệu gốc (tên, SĐT, email, ghi chú lưu ở đó); phần còn lại ở `mkt_koc_profiles`.
- **Username**: nhận `@ten` hoặc link `tiktok.com/@ten`, chữ thường, 2–80 ký tự `a-z 0-9 . _ -`. Duy nhất trên hồ sơ chính, tài khoản phụ và handle khai ở Dữ liệu gốc. Đổi username chính mà tên cũ đã có booking hoặc báo cáo tham chiếu thì tên cũ thành tài khoản phụ.
- Agency booking bắt buộc có agency; Shop/Organic không được có. Áp dụng ở mọi đường ghi.
- **Toàn kênh 30 ngày (nhập tay)**: GMV, số đơn, GMV LIVE, Video, thẻ sản phẩm, ngày chốt, link minh chứng `https://`. Để trống khác 0. Có số thì phải có ngày chốt; kỳ = ngày chốt − 29 đến ngày chốt.
- "Lưu trữ" KOC = chuyển đối tác sang ngừng dùng.
- **Sửa hàng loạt**: chỉ nguồn, agency, phụ trách, trạng thái; chỉ trường được tích; tối đa 500 KOC trong một giao dịch (làm hết hoặc không gì); chuyển khỏi Agency tự xóa agency; kiểm tra phiên bản; ghi lịch sử trước/sau.
- **Nhập Excel**: đúng 20 cột của mẫu cũ (tải mẫu trong app), `.xlsx/.csv`, ≤ 500 KOC, ≤ 6 MB. Chỉ tạo mới. Trùng (trong file hoặc đã có) thì bỏ qua. Còn một dòng lỗi thì **không ghi dòng nào**. Ngày nhận `YYYY-MM-DD`, `DD/MM/YYYY`, serial Excel. Số dòng trong thông báo đếm các dòng có dữ liệu (dòng trống bị bỏ).

## 4. Hai loại GMV: không bao giờ cộng

| | Toàn kênh 30 ngày | GMV Affiliate |
|---|---|---|
| Nguồn | Nhập tay trên hồ sơ | File Creator List |
| Phạm vi | Cả kênh KOC | Một gian hàng |
| Kỳ | 30 ngày đến ngày chốt | Kỳ của báo cáo |

Thiếu số liệu hiển thị "Chưa nhập" / "Chưa có", không hiển thị 0. GMV không phải lợi nhuận hay doanh thu ròng.

## 5. Creator List, đối soát, phân nhóm

- 22 cột; bắt buộc Tên nhà sáng tạo, GMV, Đơn hàng; chỉnh mapping tay được; bỏ dòng mô tả dưới tiêu đề. `(1.250₫)` là số âm; phần thập phân được làm tròn (không ghép vào phần nguyên).
- Bất kỳ dòng lỗi nào, hoặc username lặp trong file, thì không nhập gì. Tối đa 100.000 dòng, 40 MiB.
- Cùng file + gian hàng + kỳ: không nhập lại. File khác, **đúng cùng kỳ**: thay bản cũ. Kỳ **chồng lấn**: giữ cả hai, cảnh báo, không cộng. **Hoàn tác** giữ dữ liệu gốc và khôi phục bản bị thay.
- Không tạo KOC từ file.
- Tự khớp khi username trỏ tới đúng một KOC. Quyết định tay (theo gian hàng hoặc mọi gian hàng) được ưu tiên, kể cả "không phải KOC của mình". Nhiều tài khoản của một KOC được cộng gộp.
- Nhóm: `Shop`, `Agency`, `Chưa phân bổ`, `Organic / Chưa khớp`; tổng 4 nhóm luôn bằng tổng báo cáo.
  - Theo booking trong kỳ (mặc định): đúng một loại booking giao với kỳ thì vào nhóm đó, ngược lại Chưa phân bổ. Booking thiếu ngày coi là không giới hạn. Booking `Chờ xác nhận` được tính, **đã hủy không tính**.
  - Theo phân loại hiện tại: theo hồ sơ KOC.
  - Theo attribution: đúng một booking trong kỳ và đã duyệt attribution.

## 6. Booking

- Loại Shop hoặc Agency (Agency bắt buộc agency), booking fee, phí Agency, phụ trách, ngày bắt đầu/kết thúc, attribution đã duyệt, chiến dịch (chọn chiến dịch có ngân sách, hoặc ghi tên tự do, hoặc để trống).
- Trạng thái: `Chờ xác nhận`, `Đã xác nhận`, `Đang triển khai`, `Hoàn thành`, `Đã hủy`, **đổi tự do**, sửa được ở mọi trạng thái. Không cần chiến dịch, hạn giao hay số nội dung cam kết.
- `Đã tất toán` (tùy chọn) chỉ vào được khi còn phải trả = 0, không còn khoản chờ trả, không còn video Dự kiến; mở lại được.
- Hủy: khoản chờ trả tự chuyển Đã hủy (mở lại booking không khôi phục), khoản đã trả được giữ và có cảnh báo.
- Còn giữ để bảo vệ lịch sử: không đổi KOC khi booking đã có nội dung, công việc, thanh toán hoặc đơn mẫu; chỉ xóa được booking Chờ xác nhận chưa có gì.
- Thêm số liệu video và khoản thanh toán (tùy chọn) vẫn chỉ ở Đã xác nhận / Đang triển khai / Hoàn thành.

## 7. Đơn hàng mẫu

- Bắt buộc KOC và ≥ 1 dòng (SKU hoặc mã sản phẩm, số lượng ≥ 1). **Booking không bắt buộc**; nếu chọn phải đúng KOC và nguồn phải khớp.
- 10 trạng thái, đổi tự do: Chờ duyệt, Đã duyệt, Chờ lấy hàng, Đang đóng gói, Đã xuất kho, Đang vận chuyển, Đã giao thành công, Giao thất bại, Hoàn hàng, Đã hủy.
- Mã tự sinh `SM-YYYYMMDD-XXXXX`. Kho, hãng, mã vận đơn, ngày tạo/xuất/giao, phí ship, đóng gói, khác.
- Giá vốn mỗi dòng được **chụp lại** khi lưu: giá riêng của SKU, nếu không có thì theo bảng giá vốn, hoặc nhập tay. Thiếu giá thì tính 0 và được cảnh báo.
- **Đơn nội bộ để trừ kho** (khác ứng dụng cũ vốn không trừ tồn; mặc định được tích khi tạo mới, bỏ tích được):

| Trạng thái đơn mẫu | Đơn nội bộ |
|---|---|
| Chờ duyệt → Đang đóng gói | Nháp |
| Đã xuất kho, Đang vận chuyển | Đã xác nhận (tính xuất kho) |
| Đã giao thành công | Hoàn thành |
| Đã hủy | Đã hủy |
| Giao thất bại, Hoàn hàng | Giữ nguyên + cảnh báo nhập lại kho |

  Khi Đơn hàng không cho chuyển (ví dụ đơn Hoàn thành không quay về Nháp), đơn mẫu vẫn lưu và hiện cảnh báo. Marketing **không tự ghi sổ kho**; đường trừ kho duy nhất vẫn là đơn nội bộ (theo mã sản phẩm, không theo màu/size). Phí ship/đóng gói chỉ lưu ở đơn mẫu.
- "Gắn đơn có sẵn": đơn nội bộ có mục đích chứa "KOC"; dòng, giá vốn, phí được chép một lần; không tự sửa đơn gốc.
- Liên kết tạo bởi phiên bản trước: bấm **Chuyển thành đơn mẫu** (không xóa liên kết cũ). Trước khi chuyển, chúng chưa có trong báo cáo.
- Xóa = lưu trữ. Đơn nội bộ do đơn mẫu tạo còn Nháp sẽ bị hủy; nếu hàng đã xuất phải chuyển "Đã hủy" trước.

## 8. Công thức chi phí

- **Chi phí ghi nhận** = Σ(SL × giá vốn chụp lại) + ship + đóng gói + khác + booking fee + phí Agency. Không phụ thuộc đã trả. Không gồm hoa hồng, thưởng, hoa hồng ước tính của TikTok, phí tham chiếu của agency.
- Đơn mẫu và booking đã hủy bị loại (ứng dụng cũ vẫn tính ở trang Hàng mẫu/Ngân sách, thẻ 360 và hiệu suất nhân viên nên **số có thể lệch**).
- Báo cáo hàng mẫu: không lọc gì thì cộng mọi booking, phần chưa gắn đơn ghi "chưa phân bổ". Có lọc thì chỉ cộng phí của booking có đơn trong kết quả, mỗi booking một lần; phần còn lại hiện riêng. Ngày theo giờ Việt Nam; đơn thiếu ngày đang lọc bị loại và được đếm. Lọc SKU = đơn có chứa SKU, tính nguyên chi phí đơn.
- Shop và Agency, chi phí cùng kỳ: booking giao với kỳ báo cáo; đơn mẫu gắn booking đó, hoặc ngày gửi (nếu trống thì ngày tạo) trong kỳ. Nhóm của đơn mẫu theo nguồn chụp trên đơn (không phải Shop/Agency thì Chưa phân bổ).
- GMV/chi phí (2 số lẻ); chi phí trên 1.000 ₫ GMV = phần nguyên của chi phí × 1000 / GMV.

## 9. Video / LIVE / Follow-up (công việc)

Hình thức, tiêu đề, deadline, ngày đăng, link `http(s)`, phụ trách, lượt xem, ghi chú; trạng thái Chưa thực hiện, Đang thực hiện, Đã đăng, Hoàn thành, Quá hạn. Cần tiêu đề hoặc KOC; booking không bắt buộc. Ngoài trạng thái chọn tay, hệ thống tự gắn nhãn quá hạn khi qua deadline mà chưa Đã đăng/Hoàn thành.

## 10. Phần tùy chọn

### 10.1 Chiến dịch và ngân sách
Nháp → Đang chạy → Đã đóng (đóng khi không còn booking Chờ xác nhận/Đã xác nhận/Đang triển khai/Hoàn thành). Cảnh báo vượt khi chi phí ghi nhận (booking fee + phí Agency + đơn mẫu gắn booking) hoặc số đã trả vượt ngân sách. Ngân sách tháng chia theo số ngày.

### 10.2 Thanh toán
Chờ trả → Đã trả / Đã hủy; khoản đã trả bất biến, đảo bằng khoản hoàn lại. Tổng phải trả KOC = booking fee + hoa hồng (GMV video đã xác minh × %) + thưởng. Phí Agency không nằm trong công nợ.

### 10.3 Số liệu theo video
Dự kiến → Đã đăng → Đã xác minh. "GMV video" và "ROI video (GMV/đã trả)" là số riêng, không phải GMV Affiliate.

### 10.4 Import số liệu theo video (tùy chọn)
- Nhận diện cột theo tên (bỏ dấu, không phân biệt hoa thường), ví dụ: handle / Tài khoản / creator; ID video / video id / content id; URL / link; Ngày đăng / post date; Lượt xem / views; Thích; Bình luận; Chia sẻ; Đơn hàng / orders; GMV / Doanh thu / revenue; Loại / type. Dòng tiêu đề tìm trong 30 dòng đầu, cần cột tài khoản + ít nhất 1 cột khác, và **ID video hoặc URL** (ID có thể trích từ URL TikTok).
- Số chấp nhận `1.234`, `1,234`, `12,5K`, `1.2M`, `1.250.000 ₫`; số âm/chữ => dòng lỗi.
- Khoá cập nhật: (loại, ID). Dòng trùng trong file: lấy dòng cuối. Kết quả mỗi dòng: Tạo mới / Cập nhật / Không đổi / Đã xác minh (giữ nguyên) / Xung đột KOC / Handle chưa biết / Chưa có booking / Nhiều booking / Booking đã đóng / Lỗi.
- Gắn booking: booking Đã chốt/Đang thực hiện/Đã giao của KOC sở hữu handle; nếu nhiều → ưu tiên booking có chiến dịch chứa ngày đăng; còn nhiều → "Nhiều booking" (chọn chiến dịch rồi xem trước lại). **Không bao giờ tạo booking.**
- Handle chưa biết chỉ tạo KOC + tài khoản khi người dùng tích xác nhận; sau đó vẫn chưa có booking nên dòng không được nhập.
- Thông báo lỗi file: `Chỉ hỗ trợ file .xlsx hoặc .csv.`, `File vượt quá 40 MiB.`, `Không tìm thấy dòng tiêu đề: file cần có cột tài khoản (handle / Tài khoản) và ít nhất một cột số liệu hoặc ID video.`, `Thiếu cột ID video hoặc URL: không có khóa để cập nhật nội dung (không thể nhận diện video).`

## 11. Dữ liệu

Không sửa cột của bảng cũ, không xóa gì: `create_all` chỉ thêm 10 bảng mới khi khởi động lại.

| Bảng mới | Nội dung |
|---|---|
| `mkt_koc_profiles`, `mkt_agency_profiles` | Hồ sơ KOC / thông tin hợp tác agency |
| `mkt_booking_terms` | Loại booking, phí Agency, phụ trách, kỳ, attribution, tên chiến dịch tự do |
| `mkt_aff_batches`, `mkt_aff_snapshots`, `mkt_match_decisions` | Báo cáo Affiliate, dòng gốc, quyết định đối soát |
| `mkt_samples`, `mkt_sample_items` | Đơn mẫu |
| `mkt_content_tasks` | Công việc Video/LIVE/Follow-up |
| `mkt_sku_attributes` | Màu, size, giá vốn riêng, trạng thái SKU (theo mã SKU vì Dữ liệu gốc tạo lại dòng SKU khi sửa sản phẩm) |

Bảng cũ vẫn dùng: tài khoản, chiến dịch, booking, nội dung, thanh toán, lịch sử import, liên kết mẫu cũ. Vì `mkt_bookings.campaign_id` bắt buộc, booking không có chiến dịch trỏ tới một **chiến dịch giữ chỗ ẩn** (mã `~NONE`), không hiện ở API hay giao diện. Booking cũ chưa có dòng terms: loại suy từ agency, kỳ không giới hạn, phí Agency 0. KOC cũ chưa có hồ sơ: Organic cho đến khi được bổ sung.

Lịch sử: mọi thao tác ghi `audit_logs` (`marketing.*`) kèm `koc_id`, xem ở tab Lịch sử của KOC 360.

## 12. API (`/api/marketing`)

Header `Authorization` + `X-Workspace-Id`; lỗi dữ liệu trả `{message, errors[]}`; lệch version trả 409.

| Nhóm | Đường dẫn |
|---|---|
| KOC | `/koc-hub` (+`/export`, `/template`, `/bulk`, `/import/preview`, `/import/commit`), `/koc-profiles`, `/koc-profiles/{id}` (+`/360`), `/kocs`, `/accounts`, `/agencies`, `/agencies/{id}/profile` |
| Affiliate | `/affiliate/preview`, `/commit`, `/batches` (+`/{id}/rollback`, `/{id}/export`), `/unmatched`, `/decisions`, `/overview`, `/comparison` (+`/export`) |
| Đơn mẫu và chi phí | `/samples` (+`/{id}`, `/{id}/status`, `/link-order`, `/available-orders`, `/adopt-legacy`), `/sample-report` (+`/export`), `/staff`, `/products` (+`/matrix`, `/bulk-upsert`) |
| Công việc | `/tasks` |
| Booking và tùy chọn | `/bookings`, `/campaigns`, `/content`, `/payments`, `/reconcile`, `/import/*` (file video), `/reports/*`, `/budget` |

Đã bỏ: `POST /bookings/{id}/samples/order` và `/samples/link` (thay bằng `/samples`, `/samples/link-order`).

## 13. Phân quyền

Không đổi: owner/admin/manager đọc và ghi; accountant chỉ đọc (gồm xuất file); warehouse, viewer không vào được. Dữ liệu tách theo workspace. (Ứng dụng cũ có vai trò "editor" được nhập liệu nhưng không nạp báo cáo TikTok, đối soát, lưu trữ: chưa làm.)

## 14. Liên kết phân hệ

Dữ liệu gốc (đối tác, sản phẩm/SKU: module này chỉ **thêm** sản phẩm/SKU và sửa tên, ghi chú sản phẩm; gian hàng; kho), Đơn hàng (đơn nội bộ của đơn mẫu, đổi trạng thái theo đúng máy trạng thái của Đơn hàng), Tài chính (đọc bảng giá vốn; không ghi sổ), BI.

KPI BI (8): `marketing.coop_cost` (đơn mẫu tạo trong kỳ + phí của booking bắt đầu trong kỳ), `marketing.spend` (đã trả), `marketing.affiliate_gmv` (một báo cáo có ngày kết thúc mới nhất giao với kỳ; không có thì không trả KPI), `marketing.koc_gmv` (GMV video), `marketing.roi` (video), `marketing.outstanding`, `marketing.overdue_payments`, `marketing.on_time_rate`. **Đã bỏ** `marketing.active_campaigns`. Cảnh báo thêm: đơn mẫu giao thất bại/hoàn, báo cáo chồng lấn, công việc quá hạn.

## 15. Dữ liệu demo

`uv run python scripts/seed_marketing.py --api <địa chỉ API>`: chạy lại được; trên workspace đã seed bản trước sẽ chỉ bổ sung phần luồng mới. File Creator List trong seed là dữ liệu bịa.

## 16. Chưa làm / chưa kiểm chứng

- **Chưa thử với file Creator List thật** (chỉ file tổng hợp theo mapping 22 cột). Đã đo file tổng hợp 25.000 dòng trên máy dev: xem trước khoảng 7 giây, ghi khoảng 8 giây.
- **Giao diện chưa được bấm thử trên trình duyệt**, chưa xem ở 375px. Mới kiểm tra kiểu, build, và dựng thử (render phía máy chủ) các trang chính và hộp thoại với dữ liệu seed; các tab ẩn và hộp thoại SKU chưa được dựng thử.
- Chưa có: vai trò nhân viên booking; trang riêng liệt kê mọi tài khoản TikTok (quản lý trong KOC 360); xuất Excel cho danh sách agency, booking, công việc, SKU; hiển thị trạng thái vận đơn WMS theo mã vận đơn; nối đơn mẫu hoàn với module Hàng hoàn; tồn kho theo màu/size; chuyển dữ liệu từ hệ cũ.
- Ô chọn KOC trong form và danh sách đối tác giới hạn 1.000.
- Khóa chống ghi song song chưa được thử tải đồng thời.
