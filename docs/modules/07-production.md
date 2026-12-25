# Báo cáo phân hệ: Quản lý sản xuất (Production)

Phạm vi tài liệu: backend (`backend/app/models_production*.py`, `engines|services|routers/production*`), frontend (`frontend/src/pages/production/*`, `components/production-*`), test (`backend/tests/test_production*.py`), seed (`backend/scripts/seed_production.py`).
Ký hiệu: **[Đã test]** = có test tự động ở backend; **[Đã xem trên trình duyệt]** = agent đã chạy thử giao diện trên máy; **[Chưa kiểm chứng]** = chưa có test hay chạy thử.

---

## 1. Mục tiêu & phạm vi

Đặc tả sản phẩm là bộ slide **COMSFLOW — Build module Quản lý sản xuất** (48 slide, 28/11/2026), người dùng yêu cầu "update module sản xuất theo slide". Nơi slide khác với bản trước (làm theo ứng dụng đội đang dùng) thì **làm theo slide**. Chỗ slide để ngỏ dùng mặc định ở slide 47 hoặc phương án an toàn nhất (mục 9), **chưa được chủ sản phẩm duyệt**.

Luồng: *Mẫu ý tưởng → làm mẫu → nghiệm thu & chốt phiên bản → lệnh sản xuất (duyệt xác nhận) → nhận hàng & cộng dồn → QC theo mẫu chốt → hàng đạt / xử lý hàng lỗi → Tổng quan.*

Bốn số lượng luôn tách nhau: **đặt** (cam kết) · **thực nhận mới** (`received`, giữ nghĩa cũ) · **đạt QC** (sổ mới) · hàng đang xử lý lỗi. Không có OCR/AI (đã thay đổi: xem mục "Bổ sung 12/2026" cuối tài liệu), không crawler, không AQL, không ghi sổ kho, không ghi sang Tài chính, không tự tạo lệnh, không gửi gì cho xưởng.

---

## 2. Màn hình & chức năng

Trang mở đầu phân hệ là **Tổng quan** (`/production`). Người không có quyền sẽ không thấy nút; máy chủ vẫn kiểm tra ở mỗi yêu cầu.

| Nhóm menu | Màn hình | Đường dẫn | Chức năng chính |
|---|---|---|---|
| — | Tổng quan | `/production` | KPI theo 3 trục ngày, lọc xưởng/mã/màu/size/giai đoạn; mỗi chỉ số mở danh sách nguồn và xuất Excel/CSV cùng bộ lọc; cảnh báo; xếp hạng xưởng; lỗi theo mã; trạng thái mẫu hiển thị riêng |
| 01 · Sản xuất mẫu | Hồ sơ mẫu | `/production/samples` | Danh sách có tìm kiếm, phân trang; hồ sơ: định danh, thông số, ảnh & tài liệu, nghiệm thu & chốt, thị trường, lịch sử |
| 02 · Sản xuất | Lên đơn sản xuất | `/production/orders/new` | Form hiển thị ngay trên trang (không popup; nút “Tạo lệnh sản xuất” và “Lên lệnh nhanh” cũng dẫn vào trang này); trình soạn ma trận; chuẩn mẫu từng dòng + **Xác nhận sản xuất**; nút **Thêm sản phẩm mới** mở hộp thoại tạo mã/màu/size ngay trong form đơn (không chuyển trang), tạo xong tự điền mã và màu vào ô thêm sản phẩm |
| | Quản lý đơn sản xuất | `/production/orders` (+ `/history`, `/deleted`) | 3 cách xem: **Danh sách** (lọc, lịch giao, nhận theo lệnh, chốt hoàn tất có duyệt) · **Tỷ trọng** (danh sách hoặc biểu đồ tương tác: bấm/rê để xem chi tiết) · **Tiến độ**; Lịch sử & giao nhận và Lệnh đã xóa là hai nhãn của mục này |
| | Đề xuất lên đơn sản xuất | `/production/forecast` | Công thức theo SKU, hàng chờ có ETA, cảnh báo hết tồn trước ngày về, lên lệnh nhanh (chỉ điền sẵn), thêm SKU mới |
| 03 · Nhập hàng về | Nhận đơn hàng sản xuất | `/production/receiving` | Nhập đúng mẫu **Phiếu kiểm kê hàng hóa về kho**: nhà cung cấp, phiếu số, ngày nhập, thời gian kiểm, người kiểm; bảng mã × màu × S/M/L/XL; xem trước FIFO → kiểm tra → xác nhận; bảng **đối chiếu thiếu / đủ** (sao chép, CSV, in A4). Đơn vị tính cố định "cái". Đọc ảnh phiếu: xem "Bổ sung 12/2026" |
| | Kiểm soát chất lượng | `/production/qc` | Nguồn chờ QC / treo vì chưa có chuẩn / hàng cũ; tạo lô, đo, checklist, phân loại, bằng chứng, gửi duyệt, duyệt; duyệt chuẩn cho hàng chưa có chuẩn. Duyệt kèm xác nhận số đạt sẽ nhập kho khi thiết lập đang bật |
| 04 · Hàng lỗi/hỏng | Danh sách hàng lỗi | `/production/defects` | Lọc theo xưởng, lệnh, mẫu chốt, SKU, lỗi, mức độ, người xử lý, tuổi nợ, quá hạn; xuất file; hồ sơ case và thao tác (gửi sửa / hoàn trả / loại bỏ chọn **đơn vị thực hiện** là nhà cung cấp trong Master Data); **Biên bản bàn giao hàng lỗi** in A4 |
| Thiết lập chung | SKU & ảnh · Công thức gối · Tiêu chí QC · Phân quyền · Xưởng · Nguồn dữ liệu · Dữ liệu bán hàng · Chứng từ & ảnh · **Tra cứu hàng về cũ** · Sổ kho ERP | `/products`, `/formula`, `/qc-criteria`, `/permissions`, `/workshops`, `/config`, `/analysis`, `/archive`, `/legacy`, `/stock` | |

Công cụ hàng về cũ (**ma trận bao, nhập JSON**) đã đưa khỏi giao diện mới. Phiếu, JSON nguồn, biên nhận và ảnh cũ vẫn giữ và mở được ở **Tra cứu hàng về cũ** (chỉ xem). `/production/receipts`, `/auto`, `/overview` chuyển hướng sang trang mới.

**[Đã xem trên trình duyệt]** (vai trò owner, dữ liệu demo, máy chủ riêng): 19 trang mở không báo lỗi ở 1280px và 375px, không tràn ngang; các hộp thoại chính (drill-down, hồ sơ mẫu các tab, chi tiết lệnh, lịch giao, chốt lệnh, lô QC, case, duyệt chuẩn) vừa 375px. Đã thao tác thật: tạo lô QC → gửi duyệt bị từ chối vì số đo không đạt → sửa → gửi → duyệt; nhận lại hàng sửa (9 bị từ chối, 4 thành công); xem trước và xác nhận hàng về; lệnh nháp thiếu mẫu chốt bị khóa nút xác nhận.

---

## 3. Logic nghiệp vụ

Ngày nghiệp vụ theo giờ Việt Nam (UTC+7).

### 3.1 Sản xuất mẫu (slide 12–18) [Đã test]
- Trạng thái: **Ý tưởng → Đang làm mẫu → (Chỉnh sửa mẫu) → Nghiệm thu mẫu → Chốt sản xuất**. Đang làm mẫu đi thẳng Nghiệm thu được. Quay lại chỉnh sửa cần lý do.
- Ý tưởng chỉ cần tên (chưa cần SKU).
- **Gửi nghiệm thu** cần: ảnh thực tế, bảng thông số, checklist và kết quả kiểm bản mẫu cho mọi tiêu chí bắt buộc. Đang nghiệm thu thì nội dung bị khóa.
- **Không đạt** (quyền duyệt): bắt buộc điểm không đạt, người yêu cầu, lý do, ảnh. Mỗi vòng được giữ, không ghi đè.
- **Chốt** (không đổi được bằng ô trạng thái): cần tên, mã SP, In/Trơn, phạm vi màu–size, chất liệu; mỗi điểm đo có mã, tên, phương pháp, đơn vị cm/mm, ảnh minh họa, giá trị và dung sai −/+ cho từng size; mỗi màu có ảnh chuẩn; mọi tiêu chí bắt buộc "đạt" trên bản mẫu. Lỗi trả về **từng trường thiếu**; bản nháp vẫn lưu được.
- Chốt tạo **snapshot + SHA-256** (thông số, min/max, checklist, ảnh chuẩn theo mã băm), tạo SKU còn thiếu trong phạm vi duyệt, lưu snapshot số bán nội bộ của vòng duyệt. Trigger CSDL chặn sửa/xóa bản đã chốt và tệp gốc.
- Sửa sau chốt = **phiên bản mới** (cần lý do); bản cũ vẫn hiệu lực tới khi bản mới được chốt.
- **Ghi chú thị trường** (nguồn, ngày, độ tin cậy, đối thủ, giá, lượt bán quan sát) không bao giờ vào nhịp bán hay đề xuất gối. Ảnh nhận diện ở "SKU & ảnh" không dùng cho QC.

### 3.2 Lệnh, cổng xác nhận và lịch giao (slide 19–21) [Đã test]
- Lệnh mới **luôn là Nháp**. Chỉ **Xác nhận sản xuất** (quyền duyệt lệnh) đưa lệnh ra khỏi Nháp, khi mọi dòng gắn được một phiên bản đã chốt đúng mã–màu–size. Dòng chưa chọn tay lấy bản **đang hiệu lực lúc duyệt**; nếu hai mẫu cùng phù hợp thì bắt chọn. Sửa, đổi hàng loạt hay tạo thẳng không vượt được cổng.
- Chuẩn gắn trên **từng dòng**, không tự đổi theo bản mới. Đổi chuẩn lệnh đã xác nhận: quyền duyệt + lý do, chỉ áp cho lần nhận sau.
- Sau xác nhận: đổi SKU/số đặt, hủy/khôi phục phần chờ, lịch giao, chốt, xóa cần quyền duyệt lệnh; không quay về Nháp. Quy tắc cũ vẫn giữ (dòng đã nhận khóa SKU, không giảm dưới số đã nhận; mã lệnh giữ chỗ vĩnh viễn; version; nhật ký trước/sau).
- **Trạng thái nội bộ cũ giữ nguyên tên**; giai đoạn hiển thị (`stage`) được suy ra theo LOGIC §5: Nháp → *Nháp*; Đã gửi xưởng / Đã xác nhận / Đang sản xuất **mà chưa nhận gì** → *Chờ giao* (cách gọi cũ *Đã xác nhận* / *Đang sản xuất* vẫn nằm ở trường `stage_detail` và bộ lọc giai đoạn của Tổng quan vẫn nhận); đã nhận và còn chờ → *Chờ giao / giao dở* (giữ nhãn cũ); hết chờ giao chưa chốt → *Đã giao đủ, chờ chốt*; có bản chốt → *Hoàn tất có duyệt*; Tạm dừng, Đã hủy phần còn lại, Đã xóa.
- **Lịch giao theo đợt:** tổng các đợt ≤ số đặt; ngày không giờ = hết ngày VN; thời điểm có giờ bắt buộc có múi giờ. Mỗi lần đổi tạo bản lịch mới (giữ bản cũ; bản đầu tiên là **baseline**), sau xác nhận cần lý do; mỗi đợt có `owner` (chủ việc). Chi tiết lệnh trả `schedule` (lời hẹn hiện hành), `schedule_baseline` (lịch gốc kèm số đúng hạn) và `schedule_history` (từng dòng: các phiên bản hẹn, ai đổi, lúc nào, lý do, số ngày trượt so với gốc). Mỗi lượng nhận được gán cho **một** đợt (đợt hẹn sớm trước). Đợt giao bù gắn với case.
- **Chốt hoàn tất:** chặn khi còn hàng lỗi chưa quyết định (kể cả giao bù chưa giao), hàng có chuẩn chưa kiểm, hoặc lô QC chưa duyệt. Thiếu, dư, hàng chưa đánh giá phải được đánh dấu duyệt từng loại + lý do. Biên bản chốt lưu số dư; phần chưa giao là cam kết đã đóng (không còn trong đề xuất gối, đối soát). Mở lại cần lý do, giữ cả hai bản ghi.

### 3.3 Công thức đề xuất gối (slide 22) [Đã test]
- `SL cần = max(0, nhịp bán × ngày phủ − tồn khai báo − hàng chờ hợp lệ)`; nếu > 0 thì `ceil(max(cần, MOQ) / lô) × lô`.
- Mặc định mục tiêu 5, lead 3, an toàn 0, không cộng lead, lô 1, **MOQ 1, nhịp bán 2 ngày**. Mỗi lần lưu là một **phiên bản công thức**; lệnh tạo từ đề xuất lưu phiên bản và số đề xuất.
- **Nhịp 5 ngày** chỉ dùng khi đã bật **và** đủ 5 ngày hoàn chỉnh (nằm trong kỳ của file xuất sau 23:55 ngày đó; ngày không bán = 0). Thiếu thì vẫn tính 2 ngày kèm cảnh báo. "Ngày tồn mục tiêu 5" không phải "nhịp bán 5 ngày".
- **Hàng chờ hợp lệ:** phần chưa giao của lệnh đã xác nhận (hoặc lệnh cũ đang chạy), có ETA từ hôm nay đến hết ngày phủ; ETA lấy từ đợt giao, dòng chưa có lịch dùng ngày hẹn của lệnh. Quá hẹn / chưa hẹn / Nháp / Tạm dừng / hủy / chốt / xóa: không trừ. Ô "đang về" gõ tay không còn dùng trong công thức. Hàng đang gửi sửa không tính là hàng chờ.
- Chưa nhập tồn ≠ 0. Vòng đời, SL test và cách đọc file bán hàng, file tồn, file kế hoạch giữ như trước.

### 3.4 Hàng về và cộng dồn FIFO (slide 23–27) [Đã test]
- Dùng lại bộ tính FIFO cũ (ngày lập lệnh → ngày tạo → mã → ID; thủ công giữ chỗ trước; không dùng lại sức chứa; xem trước 15 phút; một giao dịch; gửi lại không ghi đôi).
- **Chặn theo chuẩn:** nếu SKU đang chờ ở các lệnh dùng **chuẩn khác nhau** (kể cả lệnh chưa có chuẩn), tự động bị dừng dù FIFO chưa chắc chạm tới lệnh thứ hai. Người nhập chọn lệnh, xác nhận "chia FIFO và tách lô theo chuẩn", hoặc ghi chưa đối chiếu. Đổi chuẩn sau khi xem trước → 409. Nhiều xưởng chưa chọn xưởng: dừng như cũ.
- Trong một phiếu, biên nhận được tạo theo đúng thứ tự FIFO (thứ tự dùng để chia kết quả QC).
- Mỗi dòng biên nhận mới và mỗi dòng chưa đối chiếu mới tạo **một nguồn QC**. Chuẩn của nguồn = chuẩn đã duyệt của dòng lệnh **tại lúc nhận**; không có thì QC **treo**.
- Nhận hàng không đổi tồn, không đổi "đang về", không là "đạt".
- **Ghi lùi ngày** (mọi ngày trước hôm nay) cần quyền duyệt ngoại lệ nhận hàng; không nhập giờ thì tính là cuối ngày đó. `received_at` phải có múi giờ và khớp ngày VN.

### 3.5 Duyệt chuẩn cho hàng chưa có chuẩn (slide 18, 26) [Đã test]
Quyền duyệt QC. Chọn **phiên bản đã chốt cho đúng lô**, hoặc **chuẩn ngoại lệ** (tiêu chí + tệp bằng chứng bắt buộc). Bắt buộc lý do, phạm vi (một mã–màu–size mỗi lần); có thể ánh xạ màu/mã ghi chưa rõ (giữ nguyên mô tả nguồn). Không tự lấy bản mới nhất, không sửa biên nhận, không sinh kết quả đạt; nguồn đã có kết quả thì không đổi chuẩn.

### 3.6 QC theo nguồn (slide 28–31) [Đã test]
- Một lô = cùng mã–màu–size, cùng xưởng, **cùng chuẩn** (khác chuẩn bị từ chối). Gửi chuẩn khác → 409.
- Mỗi nguồn: số **thực kiểm** và các dòng phân loại Đạt / Cần sửa / Loại. Có thể nhập tổng cả lô rồi xem trước cách chia theo thứ tự nhận (đạt trước). Ví dụ slide 27: A150 đạt 150; B150 đạt 90, sửa 60.
- Số đo theo từng sản phẩm đo, đơn vị phải trùng chuẩn; đạt/không đạt tính từ min/max đã khóa (64 ± 0,5 → 63,5–64,5).
- Không gửi duyệt được khi: thiếu số đo/tiêu chí bắt buộc; phân loại ≠ số thực kiểm; vượt số còn chờ; số sản phẩm đo không đạt > số cần sửa + loại; có tiêu chí không đạt mà không có hàng lỗi; dòng lỗi thiếu mã lỗi; có hàng lỗi mà thiếu ảnh lỗi.
- **Override** "không đạt": quyền duyệt QC + lý do + bằng chứng của chính lô; kết quả gốc vẫn lưu.
- Duyệt (quyền duyệt QC) trong một giao dịch có khóa nguồn: kết quả, số đo, lượng đạt, case lỗi, lịch sử; có Idempotency-Key. Lô đã duyệt bất biến. Người tự ghi tự duyệt được, đánh dấu `self_approved`.
- Bảo toàn trên mỗi nguồn: `nhận = đạt + chờ QC/tái QC + chờ sửa + loại/hoàn trả`. Hàng trước nâng cấp là `LEGACY_UNASSESSED`, ngoài mọi tỷ lệ.

### 3.7 Hàng lỗi / hỏng (slide 32–36) [Đã test]
- Mỗi dòng phân loại "cần sửa" hoặc "loại" mở **một case**; nhiều mã lỗi trên cùng dòng vẫn là một lượng sản phẩm. Tách case giữ nguyên tổng.
- Số lượng chỉ đổi qua **sổ thao tác chỉ ghi thêm**: duyệt phương án (Sửa / Hoàn trả / Loại) → gửi sửa (cần nơi sửa, hạn) → **nhận lại hàng sửa** (≤ số ở xưởng, cần số phiếu, *không* tăng nhận mới) → tái QC (đạt / sửa tiếp / loại); hoàn trả; loại bỏ (bắt buộc biên bản); chấp nhận mất; đóng (khi không còn lượng mở và không còn giao bù chờ); mở lại.
- **Giao bù** là thao tác khác: duyệt số được bù (≤ số đã loại/hoàn trả), xem trước, xác nhận → **biên nhận mới** (nhận mới tăng, số đặt giữ nguyên, được vượt sức chứa vật lý), nguồn QC mới kiểm theo **chuẩn của lô gốc trong case**. Không tạo lệnh giả.
- Trạng thái công việc suy ra: OPEN → PLAN_APPROVED → IN_ACTION → AWAIT_REQC → RESOLVED → CLOSED.

### 3.8 KPI Tổng quan (slide 8–11) [Đã test]
- Ba **trục ngày không trộn**: ngày lập lệnh (cohort lệnh + số dư hiện tại), ngày nhận (hàng về trong kỳ, gồm chưa đối chiếu), ngày duyệt QC (kết quả duyệt trong kỳ). Chỉ số không áp dụng hiện "—" kèm lý do. Chưa có dữ liệu hiện "—", không ghi 0 giả.
- Cohort lệnh: bỏ lệnh đã xóa và nháp chưa duyệt (có ghi số loại trừ). Chờ giao, thiếu đạt, giao dư, đạt dư tính **theo từng dòng**. "Còn thiếu đạt QC" = Σ max(đặt − đạt QC, 0) theo dòng, **đúng con số trong chi tiết lệnh**; loại phần đã hủy/đóng. Dòng lệnh cũ chưa từng vào QC **được tính đủ** (không có gì được coi là đạt) nhưng mang cờ `legacy_unassessed` / nhãn "chưa đánh giá" và có chỉ số con `shortage_unassessed` (chi tiết lệnh: `quality.shortage_unassessed`, từng dòng `quality.unassessed`) để không bị đọc thành hàng lỗi.
- **Chờ kiểm / chờ sửa tách theo nơi hàng đang nằm:** `pending_qc` = `pending_first_qc` (chờ kiểm lần đầu) + `awaiting_reqc` (đã về, chờ tái QC); `rework_open` = `at_workshop` (đã gửi sửa, chưa về) + `rework_unsent` (cần sửa, chưa gửi). Mỗi khóa có drill-down và file xuất riêng; chi tiết lệnh có cùng bốn trường trong `quality`.
- **Bộ lọc `order`** (mã lệnh, không phân biệt hoa thường, hoặc id) áp cho mọi chỉ số, biểu đồ, bảng xếp hạng, cảnh báo, drill-down và file xuất; hàng không thuộc lệnh nào (chưa đối chiếu) rơi ra khi đã chọn lệnh.
- FPY = đạt lần đầu / thực kiểm lần đầu; tỷ lệ lỗi = sản phẩm lỗi duy nhất / thực kiểm lần đầu; "lượt ghi nhận lỗi" tính riêng.
- **OTD** dùng cohort riêng: đợt giao có ngày hẹn trong kỳ và đã đến hạn; đo theo **lịch gốc (baseline = bản đầu tiên xưởng cam kết)** nên hẹn lại ngày sau không xóa việc trễ (`otd_qty`, `otd_batch`). Số đo theo lời hẹn mới nhất chỉ là số phụ (`otd_latest_qty`, `otd_latest_batch`); dòng chưa có lịch là "chưa đủ dữ liệu". Ví dụ slide 10: hẹn 100, 60 đúng ngày, 40 trễ → OTD SL 60%, OTD đợt 0%.
- Mỗi giá trị được tính từ chính danh sách dòng mà drill-down và file xuất trả về, nên tổng khớp nhau trên toàn bộ dữ liệu (test đối chiếu mọi chỉ số với nhiều bộ lọc). Một lần trả lời đọc trong một snapshot `REPEATABLE READ`; mở drill-down là một lần đọc mới.

---

## 4. Dữ liệu

Dự án chưa có migration (`create_all` chỉ tạo bảng còn thiếu). **Đợt này không DROP/ALTER bảng nào; mọi dữ liệu mới nằm trong 25 bảng mới.** Lệnh hay biên nhận không có dòng tương ứng ở bảng mới = **dữ liệu cũ**; không backfill, không tự PASS.

| Bảng mới | Nội dung |
|---|---|
| `prd_capability_grants`, `prd_events`*, `prd_requests`*, `prd_files`*, `prd_formula_versions`* | quyền theo người, lịch sử, idempotency, tệp, công thức |
| `prd_samples`, `prd_sample_versions`†, `prd_sample_reviews`*, `prd_sample_market_notes`* | mẫu, phiên bản, vòng nghiệm thu, thị trường |
| `prd_order_meta`*, `prd_line_bindings`*, `prd_order_confirmations`*, `prd_delivery_batches`*, `prd_order_closures`*, `prd_order_closure_reversals`* | đánh dấu lệnh mới, chuẩn từng dòng, duyệt, lịch giao, chốt |
| `prd_receipt_meta`*, `prd_qc_sources`*, `prd_source_standards`*, `prd_baselines`* | thời điểm nhận; nguồn vật lý (đúng một trong dòng biên nhận / dòng chưa đối chiếu, ràng buộc CHECK + unique) |
| `prd_qc_batches`†, `prd_qc_dispositions`*, `prd_qc_measurements`*, `prd_acceptances`* | lô QC, phân loại, số đo, lượng đạt duy nhất |
| `prd_defect_cases`, `prd_defect_actions`* | case và sổ thao tác |

\* chỉ ghi thêm (trigger chặn UPDATE/DELETE). † khóa khi `state = 'approved'`. Các bảng `prd_*` trước đó giữ nguyên cấu trúc; ảnh phiếu cũ vẫn ở `prd_images`.

---

## 5. API (tiền tố `/api/production`)

| Nhóm | Endpoint | Quyền ghi |
|---|---|---|
| Tổng quan | `GET /dashboard`, `/dashboard/rows?metric=`, `/dashboard/export?metric=&format=` (bộ lọc: basis, date_from, date_to, supplier, sku, color, size, status, **order**) | đọc: mọi vai trò kể cả viewer |
| Mẫu | `GET, POST /samples` · `GET, PUT /samples/{id}` · `POST /samples/{id}/status, /versions, /market-notes` · `PUT /sample-versions/{id}` · `POST, DELETE …/files` · `GET …/evidence` · `POST …/reject` · `POST …/approve`⚷ · `GET /files/{id}/data` | sample_edit, sample_approve |
| Lệnh | `GET /orders/{id}/standards, /closing-check` · `GET /standards` · `PUT /orders/{id}/bindings, /schedule` · `POST /orders/{id}/confirm, /close, /reopen-closure` (cùng các route lệnh cũ) | order_edit, order_approve |
| Hàng về | `POST /incoming`, `/incoming/{id}/allocate, /confirm` · `POST /orders/{id}/receipts`⚷ | receive (+ receive_exception) |
| QC | `GET /sources, /qc-batches, /qc-batches/{id}` · `POST /baselines` · `POST /qc-batches, …/allocate-preview, …/files` · `PUT /qc-batches/{id}` · `POST …/submit⚷, …/approve⚷, …/send-back, …/discard` · `GET, PUT /qc-criteria` | qc_record, qc_approve, settings |
| Hàng lỗi | `GET /defect-cases` (lọc supplier, sku, **color, size**, order, standard, defect_code, severity, assignee, status, overdue, min_age, q; `options` có thêm `color`, `size`) `, /defect-cases/{id}` · `POST …/actions⚷, …/files, …/replacement/preview, …/replacement/confirm⚷` · `GET /export/defects` | defect_handle, defect_approve, receive |
| Thiết lập | `GET /permissions` · `PUT /permissions/{user}` · `GET, POST /workshops` · `PUT /policy` · `GET /legacy-lookup, /legacy-lookup/slips/{id}` | owner/admin, settings, plan |

⚷ = bắt buộc `Idempotency-Key` (cùng khóa + cùng nội dung → trả kết quả cũ; khác → 409). Bản ghi sửa được có `version` (lệch → 409). Lỗi: 401, 403 thiếu quyền, 404 không có (kể cả của workspace khác), 409, 413, 422. API dùng Bearer token nên không có CSRF cookie. Các API cũ của JSON/ma trận bao và đối soát "đang về" vẫn còn nhưng không còn trên giao diện.

---

## 6. Phân quyền (slide 37) [Đã test]

Mỗi người có **nhiều quyền**; máy chủ kiểm ở mỗi thao tác. Không đổi mô hình vai trò trong `models.py`; quyền **xem** vẫn theo `MODULE_ACCESS` (viewer không vào được các màn nghiệp vụ). **Ngoại lệ theo BUILD_PLAN §4 ("Xem báo cáo trong phạm vi" mở cho mọi vai trò): viewer đọc được `GET /dashboard`, `/dashboard/rows`, `/dashboard/export` và `/lookups`** (trả `reports_only: true`, không có quyền ghi nào); mọi ghi và mọi API khác vẫn 403. Chỉ Owner/Admin sửa quyền, kèm lý do, lưu trước–sau. Owner luôn đủ quyền; quyền `admin` chỉ đi với vai trò owner/admin.

| Quyền | owner/admin | manager | warehouse | accountant |
|---|---|---|---|---|
| plan, order_edit, order_approve | ✓ | ✓ | – | – |
| sample_edit, sample_approve | ✓ | ✓ | – | – |
| receive | ✓ | ✓ | ✓ | – |
| receive_exception | ✓ | ✓ | – | – |
| **qc_record** | ✓ | **– (phải cấp riêng)** | – | – |
| qc_approve, defect_approve, settings | ✓ | ✓ | – | – |
| defect_handle | ✓ | ✓ | ✓ | – |
| admin (đảo phiếu, nhập toàn file tồn) | ✓ | – | – | – |

---

## 7. Liên kết với phân hệ khác
- **Dữ liệu gốc:** xưởng = Đối tác NCC; chốt mẫu / SKU mới tạo Sản phẩm nếu chưa có (không sửa sản phẩm đã có).
- **Sổ kho dùng chung:** nhận hàng **không bao giờ** làm tăng tồn. Duyệt QC chỉ nhập kho phần **đạt** khi bật thiết lập *Nhập kho khi duyệt QC* (trang Sổ kho ERP, mặc định **tắt**) và đã chọn kho đang hoạt động: mỗi nguồn một dòng `production_in`, khóa `prd-qc:{lô}:{nguồn}` nên không ghi đôi. Hàng cần sửa hoặc loại không vào kho. Lô đã duyệt là bất biến, nên **không có thao tác hủy** dòng nhập này; sửa tồn qua “Điều chỉnh tồn”. Lô tái QC (hàng sửa xong) cũng nhập phần đạt của nó.
- **Đơn hàng / Tài chính:** đề xuất gối chỉ dùng file đơn TikTok nhập tại phân hệ; không ghi giá vốn hay bồi thường.
- **Đường tắt menu** (`lib/apps.ts → RELATED`): Đề xuất gối → Sản phẩm & SKU; Đơn sản xuất, Xưởng → Đối tác; Lịch sử → Giá vốn; Dữ liệu bán → Đơn hàng; SKU & ảnh → Sản phẩm; Phân quyền → Tài khoản; Sổ kho ERP → Kho.
- **BI** (`services/production_kpis.py`): `production.critical_skus, suggested_units, pending_units, overdue_orders, units_received, unmatched_units, quality_short_units, pending_qc_units, open_defect_units`; `fpy_pct`, `otd_qty_pct` chỉ xuất hiện khi kỳ có dữ liệu. Cảnh báo: `critical_skus, missing_stock, overdue_orders, unmatched_receipts, over_receipts, qc_blocked, late_batches, late_cases`.

---

## 8. Kiểm thử

149 test của phân hệ trên PostgreSQL thật (DB test riêng):

| File | Số test | Nội dung |
|---|---|---|
| `test_production_uat.py` | 12 | **UAT-01 … UAT-12** (slide 44–45) bằng số của slide, có assertion dữ liệu |
| `test_production_quality.py` | 26 | ví dụ slide 10, 22, 25, 27, 29, 31, 33, 35, 36; ca âm trong ghi chú slide 45; vòng nghiệm thu, chọn chuẩn, lịch giao, baseline, đảo phiếu, đối chiếu mọi KPI ↔ drill-down ↔ file xuất, tra cứu cũ |
| `test_production_logic.py` | 7 | quyết định theo LOGIC.md: OTD theo lịch gốc + lịch sử đổi hẹn, thiếu đạt QC thống nhất (cờ chưa đánh giá), tách chờ kiểm/chờ sửa, lọc theo lệnh, lọc case theo màu/size, nhãn Chờ giao, U14 số âm / bằng 0 không ghi một phần |
| `test_production_engine.py`, `test_production.py`, `_data.py`, `_incoming.py`, `_stock_handover.py` | 104 | quy tắc trước đó; đã sửa theo cổng xác nhận (thêm 1 version và 1 dòng nhật ký), công thức mới (hàng chờ cần ETA) và dashboard mới |

- UAT-06 và ca "hai lô QC tranh cùng lượng" chạy **hai luồng thật**: một kết nối riêng giữ khóa dòng cho tới khi cả hai yêu cầu cùng chờ trong PostgreSQL rồi mới nhả.
- UAT-12 đặt "hôm nay" = 12/12/2026 để dùng đúng ngày 10/12 và 11/12.
- UAT-11 dùng fixture `tests/prd_legacy.py` (ghi đúng như mã cũ: chỉ bảng cũ). Ngoài ra đã **diễn tập nâng cấp** (mục 10.3).
- Đã thử làm hỏng 5 chốt chặn (chặn theo chuẩn, FPY tính cả tái QC, bỏ idempotency khi nhận, bỏ kiểm snapshot xem trước, coi hàng trễ là đúng hạn): test tương ứng đều đỏ.
- Không có test tự động cho giao diện; frontend kiểm bằng `npx tsc -b && npx vite build` và xem tay (mục 2).

---

## 9. Quyết định mặc định và khác biệt — chờ chủ sản phẩm duyệt

### 9.1 Mặc định slide 47
Quản lý duyệt, cho kiêm nhiệm có audit · QC ghi số thực kiểm, không AQL · mặc định không ghi sổ kho (bật được bằng thiết lập “Nhập kho khi duyệt QC”, mục 3.6) · hỗ trợ nhịp 5 ngày, mặc định 2 · chốt thiếu/dư cần quyền và lý do · hàng cũ nhận được, QC chờ chuẩn được duyệt, không tự PASS.

### 9.2 Chỗ slide để ngỏ, đã chọn phương án an toàn
1. Quyền mặc định như bảng mục 6 (manager không mặc định được ghi QC; manager được nhận hàng như trước).
2. Chốt mẫu đòi ảnh minh họa cho từng điểm đo, ảnh chuẩn cho từng màu, mọi tiêu chí bắt buộc đạt.
3. Chặn tự động khi SKU chờ ở nhiều chuẩn, kể cả khi FIFO chưa chạm lệnh thứ hai.
4. Chuẩn của nguồn cố định lúc nhận. Hàng nhận khi lệnh còn Nháp vẫn treo sau khi lệnh được xác nhận (cần duyệt chuẩn).
5. Mọi ngày nhận trước hôm nay là "ghi lùi" (cần quyền ngoại lệ).
6. **OTD đo theo lịch gốc** (bản đầu tiên) — chủ sản phẩm đã chốt, LOGIC.md thắng; trước đây là bản mới nhất. Số theo lời hẹn mới nhất giữ làm số phụ `otd_latest_*`. Không gồm lệnh đã xóa/hủy và đợt giao bù; lệnh đã chốt bỏ phần chưa giao của đợt đến hạn sau lúc chốt.
7. Dòng lệnh chưa có lịch dùng ngày hẹn chung **chỉ** cho công thức gối, không cho OTD.
8. Giao bù kiểm theo chuẩn của lô gốc trong case.
9. Phiếu đã có kết quả QC (hoặc đang trong lô chưa duyệt) và phiếu giao bù không đảo được.
10. Mọi dòng lệnh, kể cả lệnh cũ chưa từng vào QC, được tính đủ trong "còn thiếu đạt QC" (hàng cũ chưa đánh giá không được coi là đạt); phần của dòng chưa từng vào QC được gắn nhãn "chưa đánh giá" và tách thành chỉ số con `shortage_unassessed`, để Tổng quan và chi tiết lệnh luôn cùng một con số.
11. Lệnh cũ giữ trạng thái nội bộ tự do và được sửa bằng quyền soạn lệnh; không được rời Nháp nếu chưa xác nhận.

### 9.3 Khác với slide
- **Cập nhật theo file Canva “Logic module dự báo lệnh SX”:** (1) menu 01–04 và tên mục đổi theo slide 4; (2) ĐVT cố định “cái”; (3) mẫu nhập hàng theo phiếu giấy: mỗi ô S/M/L/XL có số là một dòng nhận, mã được chuẩn hóa (Miu 01 → MIU01), màu khớp đúng (không phân biệt hoa thường, dấu) hoặc theo bảng alias, nếu không thì vào “chưa đối chiếu”, bao số bỏ trống kế thừa dòng trên; (4) **biên bản bàn giao chỉ ghi nhận**, không đổi số lượng case; số biên bản dùng làm số chứng từ khi chạy “Hoàn trả xưởng”; (5) chưa có mẫu biên bản của công ty nên dùng mẫu tự thiết kế A4; (6) thêm sản phẩm mới làm ngay trong form đơn bằng hộp thoại (route `?return=order` ở SKU & ảnh vẫn còn nhưng form đơn không còn dùng).
- **Bảng thông số mẫu:** để gửi nghiệm thu phải có ba điểm đo bắt buộc **Dài áo, Rộng ngực (ngang ngực), Dài tay** (so tên không phân biệt dấu/hoa thường); mỗi điểm vẫn cần chuẩn + dung sai từng size đã chọn và ảnh minh họa. Nút “Thêm bộ điểm đo chuẩn của áo” thêm sẵn 5 điểm (cộng Rộng vai, Rộng gấu). Hộp thoại **Mẫu mới** cũng có sẵn bảng thông số (chọn size, số đo chuẩn từng size, dung sai ±; sẵn Dài áo, Rộng ngực, Dài tay) và lưu vào phiên bản nháp đầu tiên ngay khi tạo. Chỉ áp dụng cho áo; mã không phải áo cần mở rộng danh sách `CORE_POINTS`.
- **QC bắt đầu từ phiếu nhận hàng:** trang Kiểm soát chất lượng mở ở tab **Phiếu nhận hàng** (mỗi phiếu: lệnh, xưởng, ngày, ghi chú đầu phiếu, số nhận / chờ kiểm / đạt / sửa / loại). Mở phiếu thấy từng dòng mã·màu·size, mẫu chuẩn áp dụng và nút “Kiểm dòng này” tạo lô QC. Số phiếu ở các tab khác cũng bấm mở được phiếu.
- **Đối chiếu số đo với mẫu:** trong lô QC, mỗi sản phẩm đo được so từng điểm với khoảng chuẩn ± dung sai của mẫu chốt; panel “Đối chiếu với mẫu chuẩn” tính số đo đủ / đạt / lỗi lệch số đo (và điểm nào lệch). Nút “Dùng kết quả này” điền số thực kiểm, đạt và lỗi (Cần sửa, mã “Sai thông số”) vào lô. Chỉ tính sản phẩm đã đo đủ mọi điểm; **không suy ra cả lô từ vài sản phẩm** (giữ đúng nguyên tắc slide). Lỗi ngoại quan vẫn nhập tay.
- **QC “treo”:** hàng đã về nhưng mã chưa có mẫu nào được chốt nên chưa có số đo/checklist để so; giao diện gọi là “Chưa có mẫu chuẩn (treo)” kèm giải thích. Nút **Tạo dữ liệu mẫu để thử QC** (quyền `settings`, `POST /production/qc-demo`) thêm một mã có mẫu chuẩn (vào Chờ QC) và một mã không có mẫu (vào Chưa có mẫu chuẩn), dán nhãn “(thử)”, gọi lại chính API của module với quyền của người bấm.
- Bảng mới: `prd_settings`, `prd_action_executors`, `prd_defect_handovers`, `prd_defect_handover_lines` (biên bản và đơn vị thực hiện chỉ ghi thêm, có trigger chặn sửa/xóa). Quyền đổi thiết lập nhập kho: `settings` (Owner, Admin, Manager). Duyệt QC khi kho đã chọn bị ngừng hoạt động bị từ chối (409) thay vì bỏ qua nhập kho. Biên bản không trừ số đã lập trước đó (giao diện có cảnh báo).
- Kiểm thử bổ sung: `tests/test_production_stock_handover.py` (19 test); nhóm test sản xuất 139 đạt. Cả bộ: 562 đạt, 1 lỗi sẵn có ở `tests/test_returns.py::test_many_claims_and_three_separate_amounts` (hạn claim cố định 01/12/2026 trong test, hôm nay đã qua; không liên quan thay đổi này). Không chạy hai lần pytest cùng lúc trên một CSDL test.
- Tên bảng/trường khác gợi ý slide 38–39 (giữ các bất biến). Dòng lô QC nháp nằm trong nội dung lô; chỉ thành dòng bất biến khi duyệt.
- Override do người có quyền duyệt QC tự nhập (không có bước đề nghị riêng).
- QC chưa có thao tác "góp ý / đề xuất chốt" riêng trên mẫu.
- Ghi chú thị trường chưa đính kèm tệp bằng chứng (chỉ chữ).
- Huy hiệu chuẩn mẫu hiện ở chi tiết lệnh, chưa hiện trong trình soạn ma trận.
- Công thức không tính hàng đang gửi sửa là hàng chờ.

---

## 10. Giới hạn, vận hành, chưa kiểm chứng

### 10.1 Chưa làm
AQL/lấy mẫu; OCR đọc ảnh phiếu kiểm kê; xuất HTML; hủy dòng nhập kho sau khi QC đã duyệt; KPI SLA thời gian QC; gắn lại hàng "chưa đối chiếu" vào lệnh sau khi đã ghi (vẫn QC được qua duyệt chuẩn); bồi thường tài chính; crawler; sao lưu/khôi phục diễn tập, cờ bật/tắt tính năng và chạy song song (slide 43); nhập JSON sao lưu V9; API Lark; phiếu nháp hàng về chưa xóa được.

### 10.2 Giới hạn
- Danh sách lệnh, nguồn QC, case, kho ảnh và KPI tải toàn bộ dữ liệu workspace rồi tính trong ứng dụng (chỉ danh sách mẫu phân trang ở máy chủ); **chưa đo hiệu năng** với dữ liệu lớn.
- Số dư (chờ QC, chờ sửa…) là số **tại thời điểm xem**; chưa dựng lại được số dư của ngày quá khứ.
- Hàng đã nhận nhưng chưa vào số tồn kiểm kho không còn là "hàng chờ": cần cập nhật tồn đều để tránh đề xuất thừa.

### 10.3 Nâng cấp và vận hành
1. **Trước khi triển khai:** sao lưu CSDL và **thử khôi phục** trên bản sao (chưa ai làm bước này cho đợt này).
2. Khởi động mã mới: `create_all` tạo 25 bảng mới và trigger; không cần script.
3. **Đã diễn tập trên CSDL nháp:** tạo bằng mã ở commit trước, seed, thêm ảnh phiếu cũ, rồi chạy mã mới: 95 bảng cũ **không đổi dòng hay cột nào**, 25 bảng mới rỗng; mã lệnh, ID/số biên nhận, SHA ảnh, số đã nhận giữ nguyên; đọc qua API mới không ghi gì. [Chưa kiểm chứng trên máy chủ]
4. Sau nâng cấp: cấp quyền `qc_record` (và quyền làm mẫu nếu cần) ở **Phân quyền**; khai báo tiêu chí QC; tạo và chốt mẫu trước khi xác nhận lệnh mới. Lệnh cũ vẫn nhận hàng; muốn QC thì duyệt chuẩn cho đúng lô.
5. **Quay lại:** triển khai lại mã cũ; bảng mới bị bỏ qua, dữ liệu đã ghi giữ nguyên (không DROP, không xóa sự kiện). Lưu ý mã cũ không biết cổng xác nhận và QC. [Chưa kiểm chứng]

### 10.4 Chưa kiểm chứng
File đơn TikTok, file tồn, JSON thật; tải đồng thời lớn (chỉ thử các cặp yêu cầu nêu ở mục 8); trên trình duyệt: giao diện ở vai trò khác owner, soạn/tải ảnh/chốt mẫu, lập lịch, chốt lệnh, duyệt chuẩn, giao bù, tải file xuất, in/PDF.

---

## 11. Kịch bản test thủ công với dữ liệu demo

**Chuẩn bị:** `seed_demo.py` rồi `seed_production.py` (tài khoản demo: `docs/README.md` mục 4), đăng nhập owner. Seed chạy lại không tạo thêm. Dữ liệu giả lập, ngày tương đối so với hôm nay. Con số dưới đây đúng trên **workspace mới**; workspace có dữ liệu cũ sẽ có thêm lệnh "Dữ liệu cũ".

**Seed tạo:** 5 mẫu (SAM-001 đã chốt v1 và đang sửa v2; hai mẫu đã chốt; một đang nghiệm thu; một ý tưởng); lệnh `LSX-MAU-01…05`; 3 lô QC; 2 case; 6 sản phẩm chưa đối chiếu.

1. **Tổng quan:** đặt 200 · nhận mới 155 · đạt QC 116 · chờ giao 48 · thiếu đạt QC 85 · OTD SL **60%**, OTD đợt **0%** (LSX-MAU-01 hẹn 100 hôm qua: 60 hôm qua, 40 hôm nay) · FPY 111/123. Bấm một chỉ số: tổng danh sách bằng đúng con số; xuất CSV có dòng TỔNG khớp.
2. **Hồ sơ mẫu → SAM-001:** v1 khóa (có mã băm), v2 nháp. Sửa v1: không có ô sửa. Mở mẫu MIU37 đang nghiệm thu → "Nghiệm thu & chốt": trả lại cần điểm không đạt + người yêu cầu + ảnh; hoặc chốt.
3. **Đơn sản xuất → LSX-MAU-04** (nháp): nút "Xác nhận sản xuất" bị khóa vì chưa có mẫu chốt cho MIU37 Đen (phối hồng). Mẫu đang nghiệm thu trong seed là màu Ghi tây nên không dùng được; tạo và chốt mẫu cho đúng màu–size → xác nhận được.
4. **Lập lịch giao** cho LSX-MAU-02; thử tổng đợt > số đặt → bị từ chối; đổi lịch không nhập lý do → bị từ chối.
5. **Hàng lỗi → case MIU88:** 10 mở lúc đầu, còn 5 (1 chờ sửa, 4 ở xưởng), 5 đạt lại. Nhận lại 9 → bị từ chối; nhận lại 4 → "Tái QC 4 sản phẩm". Số **nhận mới của lệnh vẫn 100**.
6. **Case MIU66** (loại 2, đã duyệt giao bù): "Xem trước" rồi xác nhận nhận hàng giao bù 2 → nhận mới của lệnh tăng 2, số đặt không đổi, có nguồn QC mới.
7. **QC:** tạo lô từ nguồn chờ; nhập số đo ngoài khoảng mà phân loại toàn "đạt" → gửi duyệt bị từ chối.
8. **Hàng về:** xưởng *Phú Thọ*, MIU88 Đen M 40 → xem trước: phần còn chờ của LSX-MAU-03 (30) vào lệnh, 10 chưa phân bổ → đồng ý ghi chưa đối chiếu → xác nhận. Tồn ở Đề xuất gối không đổi.
9. **QC → Treo:** hàng chưa đối chiếu (6 của seed, thêm 10 nếu đã làm bước 8) → "Duyệt chuẩn" cần lý do; chuẩn ngoại lệ cần tệp bằng chứng.
10. **Chốt LSX-MAU-01:** bị chặn khi case còn mở; xử lý hết rồi chốt; thiếu/dư phải đánh dấu duyệt.
11. **Phân quyền** [Chưa kiểm chứng trên giao diện; API đã test]: cấp `qc_record` cho một thành viên; accountant không ghi được gì; thủ kho không duyệt được lệnh/QC.

---

## Bổ sung 12/2026 (chưa nhập vào các mục trên)

| Chức năng | Quy tắc chính | Code |
|---|---|---|
| Ảnh phiếu nhận hàng và đọc phiếu | Ảnh lưu trong database hoặc MinIO/S3. Model đọc ảnh chỉ điền sẵn form, người nhận phải kiểm rồi mới xác nhận. Nhà cung cấp model nào có key mới hiện | `services/production_slip_ocr.py`, `components/production-slip-*.tsx` |
| TikTok Shop (chỉ đọc, qua TikToday, bên thứ ba) | Mỗi workspace chỉ thấy shop được uỷ quyền bằng link của mình; thêm, bật tắt, xóa ở Kênh bán / Shop / Sàn (Owner/Admin). Mỗi lần gọi tốn hạn mức | `services/tiktoday.py`, `services/tiktok_shops.py`, `routers/tiktok_shop.py` |
| Ghép sản phẩm TikTok với mã nội bộ | TikTok không biết mã nội bộ; chọn một lần ở "Xem TikTok Shop" → Sản phẩm, ưu tiên hơn mã đọc từ Seller SKU hoặc tên | `services/tiktok_shops.py`, `engines/production_sales.py` |
| Đồng bộ đơn TikTok vào số bán | Chỉ shop bật "Tính số bán" (mặc định tắt). Xem trước rồi mới ghi; gỡ được. Không cộng trùng với file theo mã đơn + SKU ID; dòng từ file chỉ bị đồng bộ hạ xuống khi đơn hủy | `services/tiktok_sales.py`, `components/production-tiktok-sync.tsx` |

Chưa kiểm chứng: đối chiếu đơn đồng bộ với file xuất thật của cùng ngày; shop có hàng nghìn đơn mỗi ngày.
