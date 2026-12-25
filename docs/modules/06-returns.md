# Phân hệ Hàng hoàn / Reverse Ops

Cập nhật 26/11/2026 theo logic của app hàng hoàn mà đội đang dùng (**app tham chiếu**, bản V2). Nơi hai bên khác nhau, ERP làm theo app tham chiếu.
**Cập nhật 03/12/2026:** đã gộp app **V25** (Lark Base) vào phân hệ. Nơi V25 và ERP khác nhau, **làm theo V25** (quy tắc nghiệp vụ), giữ đăng nhập và thành viên workspace của ERP. Xem mục 10 và `06-returns-v25-import.md`.
**Lưu ý:** tài liệu của app tham chiếu chỉ xác nhận **17 migration đã chạy trên hệ thống thật**. Luồng vận hành mới (migration 020) là mã mới nhất; cần hỏi đội xem họ đang dùng bản này hay bản cũ hơn.

Mã nguồn: `backend/app/{models_returns.py, routers/returns.py, engines/returns*.py, services/returns*.py}`, `frontend/src/pages/returns/*`, `frontend/src/components/returns-*`.

## 1. Luồng
File nguồn của sàn → **hồ sơ** (một yêu cầu hoàn = một hồ sơ) → kho **nhận kiện** (sổ nhận thực tế) → **kiểm hàng** → quản lý **xử lý nội bộ** + **khiếu nại**. Kho chỉ nhận được mã **đã có hồ sơ** (quét mã lạ là lỗi, không ghi gì); bằng chứng nhận có trước hồ sơ chỉ đến từ file kho (SaleWork) và được ghép khi file nguồn về.

## 2. Màn hình

| Màn hình | Nội dung |
|---|---|
| Báo cáo & tỷ lệ hoàn `/returns` | Chỉ số vận hành theo ngày phát sinh (bấm để lọc hồ sơ), bảng theo hãng; tỷ lệ hoàn theo **mẫu số nhập tay** (chưa có thì dùng số bán cùng kỳ và báo "chưa nhập mẫu số"), theo lý do / sản phẩm / kênh · **Báo cáo V25** ba đơn vị đếm |
| Nhập dữ liệu | 3 loại file có ghép cột, đối chiếu và so khác biệt trước khi lưu; nguồn phụ từ module Đơn hàng; tạo thủ công; lịch sử nhập |
| Nhận kiện | **Không cần ca**; súng quét / nhập tay / camera; 3 kiểu âm; mã khớp nhiều hồ sơ thì xác nhận danh sách; hoàn tác; **phiên bàn giao** tùy chọn (hãng, người giao, ảnh / biên bản) |
| Trạm kiểm đếm | Đếm từng SKU, 12 tình trạng, cả hồ sơ hoặc từng kiện; hướng xử lý và nhập lại kho; bằng chứng |
| Đối soát giao hoàn | "Chưa nhận – cần kiểm tra" (xuất Excel theo hãng, phân công tối đa 50 hồ sơ) · Sổ nhận thực tế (đối chiếu lại, ghép tay) · Lệch số lượng, đơn chưa có hồ sơ, mã dùng chung · **Bảng đối soát giao hoàn V25** (11 trạng thái, danh bạ ĐVVC, hẹn theo dõi, phát lại thành công) |
| Xử lý hậu mãi | Danh sách có lọc nhanh; chi tiết: nguồn, kiện, dòng hàng, xử lý nội bộ, nhiều khiếu nại, bằng chứng, lịch sử |
| Cấu hình | 12 tình trạng cố định (sửa tên, cho nhập kho, hướng mặc định); lý do hoàn |

## 3. Quy tắc nghiệp vụ

### 3.1 Nhập file nguồn
Loại: **Trả hàng – Hoàn tiền**, **Đơn giao thất bại**, **Danh sách kho đã nhận**. Chọn kênh, gian hàng, kho.
- Cột nhận theo **đúng tên đầy đủ** (không so một phần chuỗi); hai cột cùng nghĩa thì không tự chọn. Với TikTok, mã vận đơn hoàn lấy từ `Return Logistics Tracking ID`, **không bao giờ** lấy mã chiều đi `Original Logistics Tracking ID`; mỗi `Return Order ID` là một hồ sơ; SKU lấy từ Seller SKU / SKU ID, ngày lấy từ `Time Requested`.
- Đây là bản sửa **lỗi nghiêm trọng của trình đọc cũ** (lấy nhầm mã vận đơn chiều đi, gộp hai yêu cầu của một đơn, lấy tên sản phẩm làm SKU, ngày = hôm nay). Hồ sơ đã nhập bằng bản cũ nằm trong bảng cũ, không hiện nữa; **cần nhập lại file nguồn**.
- Mã dài ở dạng số đã mất chữ số (ký hiệu khoa học, số ≥ 10^15) bị từ chối.
- Định danh hồ sơ: (kênh, gian hàng, mã yêu cầu của sàn). Đơn giao thất bại dùng `DF:<mã đơn>`.
- Dòng trùng hệt bị bỏ qua; dòng mâu thuẫn hoặc lỗi → **không lưu một phần**. Xem trước có "dấu vân tay": dữ liệu đổi trước khi xác nhận → 409.
- Nhập lại file mới cập nhật nguồn, **không đụng việc kho đã làm**; file có thời điểm cập nhật của sàn cũ hơn bị từ chối; SKU vắng mặt trong file mới được giữ; đổi dòng hàng / mã sau khi kiểm → "cần kiểm lại".
- Nguồn phụ từ module Đơn hàng tạo hồ sơ `ORD:<đơn>` ở trạng thái "cần xác minh"; file của sàn thay thế hồ sơ tạm chưa được đụng tới.
- **File Shopee (V25)**: nhận bằng tiêu đề tiếng Việt (`Mã số khiếu nại`, `Số lượng Hoàn`…; đơn hủy có `Mã Kiện Hàng` / `Ngày hủy thành công`), tiêu đề lặp (`Trạng thái trả hàng` hai lần) giữ thành `__2`, file `.xls` thực chất là xlsx vẫn đọc được. Trả hàng: mỗi mã khiếu nại một hồ sơ, mã vận đơn hoàn = `Mã vận đơn trả hàng` (chưa có thì tạm dùng `Mã vận đơn giao hàng`, mã giao luôn được tìm khi quét); `Phương án` = Hoàn tiền ngay → chỉ hoàn tiền; trạng thái "từ chối / yêu cầu đã hủy" → bị từ chối; "Giao hàng hoàn trả thành công" → ghi sàn báo đã trả. Đơn hủy: chỉ nhận đơn **Đã hủy có mã vận đơn và thời gian giao hàng**, hoặc trạng thái giao không thành công; dòng khác nằm trong danh sách **loại trừ** (không phải lỗi), nhập bổ sung được bằng `include_excluded` (vào nhóm "Ngoài điều kiện · Cần xác minh"). Shopee xuất mỗi đơn vị một dòng: dòng cùng hồ sơ + SKU + phân loại + kiện được **cộng số lượng**; dòng cùng khóa mà khác tiền / trạng thái / vận đơn là lỗi. SKU: `SKU sản phẩm`, thiếu thì mã MIU/MAN trong SKU phân loại hoặc tên, rồi SKU phân loại, rồi mã tạm từ tên.
- **File đơn TikTok giao thất bại (V25)**: chỉ nhận đơn `Đã hủy` có lý do `Giao gói hàng thất bại` hoặc có `Shipped Time`; còn lại liệt kê là loại trừ (cần cột `Shipped Time`, không có cột này thì giữ cách cũ). Nguồn **"Vấn đề gửi hàng và kho vận"**: `source_mode=logistics` + `logistics_confirmed=true` + `logistics_group` (8 nhóm) — dòng đang trung chuyển được nhận, ngày báo cáo = ngày tạo đơn (đánh dấu fallback), nhóm lưu ở extras. Tùy chọn nằm trong dấu vân tay của lần nhập (cùng file đọc kiểu khác là lần nhập khác).

### 3.2 Nhận kiện (theo V25)
**Không cần ca, không cần phiên bàn giao** (phiên vẫn dùng được để ghi người giao / ảnh biên bản; mở phiên cũng không cần ca). Một lần quét nhận **mã vận đơn hoàn, mã vận đơn giao ban đầu, mã đơn hàng hoặc mã yêu cầu hoàn**.
- Mã vận đơn → nhận đúng kiện đó; mã đơn / mã yêu cầu → nhận **mọi kiện còn chờ** của hồ sơ (hồ sơ chưa có mã vận đơn nào được nhận cả hồ sơ, ghi theo mã đơn). Kho lấy từ hồ sơ khi không gửi `warehouse_id`.
- **Mã lạ = lỗi 404, không ghi gì** (không còn dòng "chờ file nguồn" từ lượt quét). Hồ sơ không cần trả hàng (chỉ hoàn tiền, yêu cầu bị từ chối, đã phát lại thành công, quản lý đã xác định không cần trả) bị từ chối **409 `NO_RECEIPT_CANDIDATES`** kèm lý do từng hồ sơ.
- Mã khớp **nhiều hồ sơ còn chờ**: trả `outcome = needs_confirmation` (không ghi gì) cùng danh sách ứng viên; gửi lại với `confirm_case_ids` = đúng danh sách đó để nhận tất cả (sai danh sách → 409). Một mã dùng chung vẫn chỉ là **một dòng sổ nhận** (giữ ở hồ sơ đầu), các hồ sơ còn lại nhận qua kiện. Đường cũ của quản lý (chọn một `parcel_id` + ghi chú ≥ 8 ký tự) vẫn dùng được.
| Kết quả | Khi nào |
|---|---|
| `received` | Có ít nhất một kiện / hồ sơ được ghi nhận (`received[]` liệt kê, mỗi kiện một sự kiện) |
| `duplicate` | Mọi thứ mã chỉ tới đã nhận trước đó (không ghi gì mới) |
| `needs_confirmation` | Mã khớp nhiều hồ sơ còn chờ, cần xác nhận danh sách |
`request_id` chống ghi hai lần (kể cả nhiều hồ sơ). Ghép tự động khi nguồn về: đúng mã, đúng kho (và shop nếu biết), đúng một ứng viên còn trống, hãng không mâu thuẫn; **giữ người và giờ nhận gốc**. Không ghép theo tên, ngày hay giá trị. Ghép tay: quản lý, lý do ≥ 8. File kho chỉ tạo bằng chứng; SKU trong file điền "số thực nhận" khi chưa kiểm, không thay cho kiểm chất lượng.
Hoàn tác: lý do ≥ 8; nhân viên kho chỉ lượt của mình trong 10 phút; bị chặn nếu đã có thao tác sau đó (các kiện cùng một lần quét không chặn nhau) hoặc có bằng chứng độc lập; hoàn tác được cả lượt nhận theo mã đơn (hồ sơ không có kiện).

### 3.3 Trạng thái hồ sơ (tính tự động)
Nghĩa vụ nhận hàng: *cần nhận / không cần / cần xác minh* (suy từ nguồn; quản lý xác minh được, quyết định đó giữ qua các lần nhập, nguồn mâu thuẫn thì gắn cờ).
Trạng thái chính: Đã nhận hoàn kho, Chưa nhận – cần kiểm tra, Đang trung chuyển, Nghi thất lạc, Đã xác nhận mất, Không cần hoàn kho, Khách chưa gửi hàng, Cần xác minh dữ liệu, Đã xử lý xong.
**Quá hạn** chỉ tính theo **ngày dự kiến hàng về do quản lý nhập**. Chỉ hoàn tiền không tính là hàng phải về.

### 3.4 Kiểm hàng
12 tình trạng: đủ, thiếu, hư hỏng, sai sản phẩm, kiện rỗng, bị tráo, mất tag, đã sử dụng, bẩn, rách, thiếu phụ kiện, khác. Phải đủ mọi SKU đang hoạt động (không có thì ghi 0). "Đủ" yêu cầu đúng số nguồn; "thiếu" cần ít nhất một SKU thiếu; "rỗng" mọi số bằng 0. Kiểm cả hồ sơ cần nhận đủ mọi kiện; kiểm riêng kiện thì hồ sơ "đã kiểm một phần" đến khi đủ. **Kiểm lại tự do**, lưu mọi lần.
Phần ERP thêm (không chặn luồng chính): chia tốt / hỏng / thiếu, hướng xử lý, **nhập lại kho** vào sổ tồn chung (không vượt số hàng tốt, không ghi trùng; khóa `return_restock2:`). Kiểm lại cho ít hàng tốt hơn số đã nhập thì **cảnh báo** để chỉnh tồn, không chặn.

### 3.5 Xử lý nội bộ và khiếu nại
Quản lý chuyển trạng thái xử lý tự do (11 trạng thái), trừ ba chốt: "Đã được bồi hoàn" cần khiếu nại có số tiền và ngày thực nhận; "Hoàn thành" cần không còn khiếu nại mở **và** đã kiểm đủ mới nhất, hoặc xác nhận không yêu cầu trả hàng. Mọi thay đổi cần ghi chú ≥ 8 ký tự; sửa đồng thời được chặn bằng `version`.
Mỗi hồ sơ có **nhiều khiếu nại**: trạng thái mở / đã gửi / thành công / không thành công / đã nhận tiền / đã đóng; ba số tiền tách biệt yêu cầu / chấp nhận / thực nhận (thực nhận cần ngày); lý do ≥ 8; bên chịu trách nhiệm, hạn, người theo dõi.
Bằng chứng: JPEG, PNG, WEBP, PDF, MP4, WEBM; kiểm nội dung đầu file; ≤ 50 MB; ≤ 40 tệp mỗi hồ sơ / phiên; lưu dưới `UPLOAD_DIR/returns/<workspace>/`.
Kiện: thêm mã, xác minh hãng, loại mã chưa nhận (file sau không tự thêm lại).

### 3.6 Báo cáo
- Vận hành: số hồ sơ theo từng nhóm, giá trị hàng cần kiểm / có vấn đề (đếm riêng hồ sơ chưa có giá trị), bồi thường thực nhận, theo hãng.
- Excel "chưa nhận cần kiểm tra": mỗi hãng một trang, 18 cột, 5 cột cuối tô vàng để hãng trả lời, mã giữ dạng văn bản, không có dữ liệu khách hàng, giá trị đơn ghi một lần.
- Tỷ lệ hoàn: khi đã nhập **mẫu số** đúng kỳ và kênh (mục 10.3) = **số đơn có yêu cầu hoàn ÷ mẫu số** (cách V25); chưa có thì giữ **số lượng hoàn ÷ số lượng bán cùng kỳ** và trả `denominator_missing = true` (số cũ vẫn có trong `return_rate_sales_based`). Giá trị thiệt hại là ước tính theo giá vốn.

## 4. Phân quyền
`warehouse` (tương ứng `staff`): nhận kiện (không cần ca); chỉ xem / kiểm / ghi chú / nhập kho hồ sơ **được phân công hoặc có kiện do mình nhận**; tải bằng chứng; phiên của mình; hoàn tác trong 10 phút. `accountant`: chỉ xem. `manager`, `admin`, `owner`: mọi thao tác. `viewer`: không có quyền.

## 5. Dữ liệu
Bảng mới `ret2_*` (conditions, cases, items, parcels, inspections, sessions, receipts, claims, events, media, imports, source_versions); `return_reasons` dùng lại. Bảng `return_*` cũ còn nguyên, không dùng, **không chuyển dữ liệu**. Không đụng dòng `stock_movements` cũ.

## 6. API chính (`/api/returns`)
`/config` · `/cases` (+ `/{id}`, `/inspection`, `/claims`, `/parcels`, `/items`, `/dispositions`, `/items/{item}/restock`) · `POST /assign` · `/receiving/{scan,undo,context,pending,recent}` (scan nhận thêm `confirm_case_ids`) · `/receipts` (+ `/{id}/verify`, `/reconcile`) · `/sessions` · `/media` · `/import/{preview,commit,history}` (thêm `source_mode`, `logistics_group`, `logistics_confirmed`, `include_excluded`), `/import/orders/{preview,commit}` · `/reports/{overview,operations,needs-check.xlsx}` · `/reconcile` · `/summary`. API V25 (mục 10): `/api/returns/v25/*`.

## 7. Liên kết
WMS (nhận diện hãng, lịch nhân viên; **ca làm việc không còn bắt buộc** khi nhận kiện); Master Data (kho, hãng); Đơn hàng (nguồn phụ, đơn chưa có hồ sơ, số bán); Tài chính (giá vốn); sổ tồn kho chung (chỉ khi bấm nhập lại kho). Module Sản xuất **không còn ghi phiếu nhập sản xuất vào sổ tồn chung** (thay đổi của module đó), nên số tồn trong sổ chung có thể chỉ phản ánh một phần.

## 8. Khác app tham chiếu, chưa làm, chưa kiểm chứng
- **Chưa port:** tỷ lệ hoàn theo nhóm đơn bán gắn đúng đơn + SKU (đã có tỷ lệ theo mẫu số nhập tay, mục 10.3); quy tắc nhóm lý do cấu hình được (hiện cố định trong mã); loại bỏ / khôi phục một đợt nhập; lưu file nguồn gốc; từ chối XLSX chứa công thức.
- **ERP thêm:** nguồn phụ từ đơn hàng, thêm dòng SKU tay, chia tốt / hỏng, hướng xử lý và nhập lại kho.
- Hồ sơ chưa xác định kho nhận được ở bất kỳ kho nào.
- **File hoàn TikTok thật chưa được thử** (chỉ file tổng hợp theo tên cột); file Shopee mới chỉ thử bằng file tổng hợp theo mô tả của V25, **chưa thử file Shopee thật**.
- Chưa thử: súng quét thật, camera trên điện thoại (Safari iPhone không hỗ trợ `BarcodeDetector`), âm thanh, tải video lớn, vai trò nhân viên kho trên giao diện (đã test qua API).
- Mặc định do bên điều phối chọn, **chưa được chủ sản phẩm duyệt:** quyền theo app tham chiếu (nhận kiện không cần ca theo V25); quy tắc quá hạn; giữ nhập lại kho và đối soát đơn hàng làm phần thêm; không chuyển dữ liệu cũ.

## 9. Kiểm thử và dữ liệu demo
`tests/test_returns_engine.py`, `tests/test_returns.py`, `tests/test_returns_v25_{import,engine,ops,receiving,shopee}.py` (PostgreSQL thật).
`uv run python scripts/seed_returns.py --api <địa chỉ API>`: 10 yêu cầu hoàn TikTok giả lập, nhận và kiểm một phần, nhập lại kho, một khiếu nại, một hồ sơ quá hạn, một kiện chưa có nguồn. Chạy lại không tạo trùng.

## 10. Phần gộp từ app V25 (03/12/2026)
Dữ liệu V25 đã nhập vào `ret2_case_extras` và các bảng `ret2_*` mới (xem `06-returns-v25-import.md`); phần dưới là **quy tắc và API** làm theo V25. Mọi thành viên có quyền Hàng hoàn đều xem và làm việc (không phân quyền theo vai trò như V25); chỉ **dữ liệu cá nhân** (tên khách, tài khoản mua, SĐT nhân viên giao / bưu cục, ngân hàng) bị che với vai trò ngoài owner / admin / manager (`personal_masked: true`). Tìm kiếm không dò ra giá trị bị che.

### 10.1 Bảng đối soát giao hoàn (`/api/returns/v25/cases`)
Một hồ sơ ERP = một "hồ sơ đối soát" V25. **Vào bảng** khi hồ sơ cần kiện về, đã nhận kho hoặc đã đánh dấu phát lại (loại: chỉ hoàn tiền, bị từ chối, quản lý xác định không cần trả, không cần nhận). 11 trạng thái V25 (+ "Đã nhận tại kho" **tính từ sổ nhận**, không tự đặt tay): trạng thái hiệu lực = Đã nhận tại kho (đã nhận đủ kiện) › Phát lại thành công › trạng thái đã lưu › "Chưa xác minh". **Cần theo dõi** = chưa đóng và (sàn báo đã trả mà chưa nhận, hoặc trạng thái Cần xác minh kho vận / Đã xác minh chưa nhận / Đang đòi đơn / Hẹn giao lại / Đang khiếu nại, hoặc nhóm kho vận khác "Đang trả lại cho người bán"). Đóng = đã nhận, phát lại, Đã bồi thường, Đã đóng đối soát. Quá hạn = hẹn theo dõi ≤ bây giờ.
Lưu bằng `PUT /cases/{id}/delivery` kèm `revision` (409 nếu lệch, trả bản mới). Luật V25: trạng thái ngoài danh sách / hồ sơ đã nhận kho chỉ giữ "Đã nhận tại kho"; "Sàn báo đã trả…" bắt buộc đánh dấu sàn báo trả; "Đã xác minh chưa nhận", "Đã bồi thường", "Đã đóng đối soát", "Phát lại…" bắt buộc ghi chú; link bằng chứng chỉ `https`; SĐT chỉ số và ký tự điện thoại. Danh bạ: khóa liên hệ = ĐVVC|nhân viên|bưu cục|SĐT nhân viên (không phân biệt hoa thường); lưu theo `contact_id` hoặc theo giá trị (tìm liên hệ cùng khóa, chưa có thì tạo); hồ sơ **sao chép** giá trị khi đổi liên hệ hoặc `refresh_contact`, sửa danh bạ sau đó không âm thầm đổi hồ sơ cũ; `contact_id` rỗng = bỏ gán. Mã vận đơn hoàn nhập thêm (`return_tracking`) thành kiện của hồ sơ để quét tìm được. Mọi lần lưu ghi `ret2_v25_audit` (trước / sau) và một sự kiện trên hồ sơ.
**Phát lại hàng thành công** (`POST /cases/{id}/redelivery`, hoặc trạng thái này trong PUT): chỉ hồ sơ **hủy / bom / giao thất bại** chưa từng nhận hoặc kiểm tại kho (mọi dấu vết nhận → 409 `REDELIVERY_WAREHOUSE_CONFLICT`), phải xác nhận rõ khách đã nhận hàng + ghi chú, ngày khách nhận không ở tương lai; nguồn "Xác minh thủ công"; hồ sơ thành "không cần trả hàng" (khóa nhận kho); **mở lại** cần đồng ý + lý do, gỡ đúng phần đã đặt. Tính vào báo cáo "đến hiện tại". Xác nhận bằng **file** (V25 `redelivery-import`) **chưa làm**.

### 10.2 Chỉ hoàn tiền (`PUT /cases/{id}/refund-classification`, `GET /refund/summary`)
Chỉ áp cho yêu cầu V25 nhận là chỉ hoàn tiền theo **loại yêu cầu của nguồn** (không theo lý do). Ba nhóm: trả hàng & hoàn tiền (`return_refund`), chỉ hoàn tiền thường (`refund_only`), hàng mẫu (`sample`). Quản lý chọn `group` = `sample` | `refund_only` (kèm `manual_reason` = `missing_items` | `wrong_items` | `other` + `custom_reason` 3–1000 ký tự) | `source` (bỏ chọn tay), hoặc chỉ `check_status` (`platform_rejected` | `platform_approved` | `pending_review`) để đổi trạng thái "Đơn đã check / chưa check" mà giữ phân loại. **Lý do hiệu lực** của hồ sơ chỉ hoàn tiền là lựa chọn của quản lý (báo cáo dùng lý do này). Idempotent theo `operation_id` (uuid): gửi lại cùng nội dung → `replayed`, khác nội dung → 409; lịch sử ở `ret2_v25_audit`.

### 10.3 Mẫu số và báo cáo V25 (`/denominators`, `/report`)
- Mẫu số = tổng đơn đã bán nhập tay cho **đúng khoảng ngày** (`from`–`to`, ≤ 366 ngày) và **kênh** (`all`, `tiktok`, `shopee`…; "tất cả kênh" là một phạm vi riêng); khóa phạm vi giữ đúng định dạng V25. Không nhỏ hơn số đơn hoàn/hủy khác nhau đã có trong phạm vi. Theo tài khoản khách (`customer_key = username:…`) chỉ manager+ tạo được.
- **Ngày báo cáo V25** (tính, **không ghi đè** `ret2_cases.return_date`; `report_date` trong mỗi hồ sơ): trả hàng = thời điểm khách gửi yêu cầu (`requested_at`; cùng giá trị `return_date` suy ra); hủy / bom = ngày hủy, thiếu thì ngày tạo đơn (`fallback = true`), dòng V25 không có ngày nào thì "chưa có ngày"; **không bao giờ** dùng ngày tải file / nhập / nhận kho. Giờ Việt Nam, tính trọn ngày cuối. `return_date` của hồ sơ hủy/bom có thể lệch ngày này (nó là ngày nguồn đầu tiên có); đổi dữ liệu đã lưu cần chủ sản phẩm duyệt.
- Báo cáo đếm theo **ba đơn vị**: dòng SKU, yêu cầu (hồ sơ), mã đơn khác nhau; tách trả hàng / chỉ hoàn tiền / hàng mẫu / hủy-bom còn lại / phát lại thành công. Tỷ lệ chỉ hiện khi **không lọc gì khác** (SKU, ĐVVC, nguồn) và có mẫu số đúng kỳ + kênh; không có thì nói rõ ("Chưa có mẫu số…").
- `GET /api/returns/v25/overview`: số liệu cho dải đầu trang (chờ nhận, vấn đề giao hoàn, hẹn hôm nay / quá hạn, chỉ hoàn tiền chưa check, kênh thiếu mẫu số tháng này).
