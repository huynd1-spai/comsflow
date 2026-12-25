# Hướng dẫn làm chung

Dành cho người viết code cùng dự án, kể cả khi chủ yếu nhờ AI viết. Quy tắc cho AI nằm ở [AGENTS.md](AGENTS.md).

## Chọn công cụ
Dùng công cụ đọc được cả thư mục code (Codex, Cursor, Claude Code…): chúng tự đọc `AGENTS.md`.
Nếu dùng ChatGPT trên web thì nó không thấy code: mỗi cuộc trò chuyện phải dán `AGENTS.md` và đúng các file liên quan, rất dễ sai.

## Cài lần đầu
Cần: Git, Node 22 trở lên, [uv](https://docs.astral.sh/uv/). Đã chạy thử trên macOS; Windows chưa thử.

```bash
git clone https://github.com/huynd1-spai/comsflow.git
```
```bash
cd comsflow/backend && cp .env.example .env && uv sync
```
Tạo database trên máy mình (không cần cài PostgreSQL). Lệnh in ra hai địa chỉ:
```bash
uv run python scripts/dev_db.py
```
Mở `backend/.env`, dán địa chỉ có `/comsflow?` vào `DATABASE_URL`, địa chỉ có `/comsflow_test?` vào `TEST_DATABASE_URL`.
**Test xóa sạch mọi bảng của `TEST_DATABASE_URL`**, không bao giờ trỏ nó vào dữ liệu cần giữ.

Chạy backend (cửa sổ 1):
```bash
cd backend && uv run uvicorn app.main:app --reload
```
Chạy giao diện (cửa sổ 2), rồi mở http://localhost:5173:
```bash
cd frontend && npm ci && npm run dev
```
Dữ liệu mẫu và tài khoản đăng nhập thử (tùy chọn, khi backend đang chạy):
```bash
cd backend && uv run python scripts/seed_demo.py
```
Tài khoản demo in trong README, mục "Run it".

Các key (đọc ảnh phiếu, TikToday) để trống vẫn chạy và test được. Không xin key của máy chủ thật.

## Mỗi việc một nhánh
**1. Lấy code mới nhất và tạo nhánh**
```bash
git switch main && git pull && git switch -c khanh/ten-viec-ngan
```
**2. Giao việc cho AI.** Mẫu:
> Đọc AGENTS.md và docs/modules/07-production.md. Việc cần làm: …(mô tả màn nào, bấm gì, mong thấy gì).
> Trước khi sửa, nói cách làm và liệt kê file sẽ sửa, chờ tôi đồng ý.

**3. Tự bấm thử trên trình duyệt**, rồi bắt AI chạy:
```bash
cd backend && uv run pytest
```
```bash
cd frontend && npm run lint && npm run build
```
**4. Xem lại file đã đổi** (`git status`). Có file lạ, `.env` hay file dữ liệu thì không commit.

**5. Commit, đẩy nhánh, mở Pull Request vào `main`**
```bash
git add -u && git status
```
```bash
git commit -m "Sản xuất: mô tả ngắn việc đã làm"
```
```bash
git push -u origin khanh/ten-viec-ngan
```
File mới tạo thì `git add <đường dẫn>` từng file. Rồi mở PR trên GitHub và điền đủ mẫu.

## Tránh conflict
- Trước khi bắt đầu, nhắn nhau đang sửa màn hình nào. Hai người không cùng sửa một màn một lúc.
- Việc nhỏ, PR nhỏ, merge trong 1–2 ngày. Nhánh để lâu là nhánh conflict.
- Có người vừa merge thì cập nhật nhánh của mình:
```bash
git fetch && git merge origin/main
```
- Báo `CONFLICT`: đừng để AI chọn đại một bên. Chụp danh sách file, hỏi chủ repo. Muốn quay lại như trước khi merge:
```bash
git merge --abort
```

## Merge và deploy
Chỉ chủ repo merge vào `main` và đưa lên máy chủ.

Trước khi merge, chủ repo xem:
- Kiểm tra tự động (tab **Checks** của PR) phải xanh hết. GitHub không tự chặn nút merge ở gói miễn phí, nên phải tự nhìn.
- Danh sách file đổi đúng với việc được giao; có đụng file dùng chung, `schema_snapshot.json`, `.github/`, test cũ thì đọc kỹ.
