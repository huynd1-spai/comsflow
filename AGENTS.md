# Quy tắc cho AI viết code (GPT, Codex, Cursor, Claude…)

Đây là ERP đang chạy thật. Làm đúng việc được giao, sửa ít nhất có thể. Trả lời người dùng bằng tiếng Việt.

## Trước khi viết code
1. Đọc `README.md` và `docs/modules/<phân hệ đang sửa>.md`.
2. Đọc code gần chỗ cần sửa và làm theo đúng kiểu đang có.
3. Nói cách làm và **liệt kê các file sẽ sửa**, chờ người dùng đồng ý rồi mới sửa.
4. Kiểm tra đang ở nhánh riêng (không phải `main`). Nếu đang ở `main`, tạo nhánh trước.

## Cấm (gặp trường hợp bắt buộc thì DỪNG và bảo người dùng hỏi chủ repo)
- Thêm, sửa, xóa, đổi tên **cột của bảng đã có** trong database. App chỉ tạo bảng mới, không đổi bảng cũ: máy chạy thật sẽ hỏng.
  Cần lưu thêm thông tin thì tạo **bảng mới**.
- Sửa tay `backend/tests/schema_snapshot.json`.
- Sửa, xóa, bỏ qua (`skip`, `xfail`) test hoặc nới điều kiện trong test **để cho qua**. Test đỏ nghĩa là code sai.
- `git push --force`, `git push --all`, `git reset --hard` lên việc của người khác, commit thẳng vào `main`, tự merge.
- Commit file `.env`, key, mật khẩu, file dữ liệu khách (xlsx, csv, ảnh phiếu), link Google Sheet thật.
- Sửa đăng nhập, phân quyền, cách lọc theo `workspace_id`.
- Sửa `Dockerfile`, `docker-compose*.yml`, `.github/`, `AGENTS.md`, `CONTRIBUTING.md`; tự deploy hoặc kết nối vào máy chủ.
- Thêm thư viện, đổi phiên bản thư viện, sửa file lock.
- Định dạng lại, đổi tên, "dọn dẹp" code ngoài phạm vi việc được giao.

## File dùng chung: chỉ sửa khi không còn cách khác, sửa ít nhất, và ghi rõ trong PR
- Backend: `app/main.py`, `app/core/*`, `app/models.py`, `tests/conftest.py`
- Frontend: `src/App.tsx`, `src/lib/*`, `src/components/ui/*`, `src/components/shell/*`, `src/index.css`

## Quy ước backend (FastAPI + SQLAlchemy 2 + PostgreSQL)
- Công thức, quy tắc: hàm thuần trong `app/engines/`. Đọc/ghi database: `app/services/`. `app/routers/` chỉ nhận request và kiểm quyền.
- Mọi bảng có `workspace_id`; mọi truy vấn lọc theo `ctx.workspace_id`, kể cả khi tra theo id người dùng gửi lên.
- Mọi endpoint có kiểm quyền (xem endpoint cạnh đó đang dùng gì). Thao tác ghi gọi `audit(...)`.
- Không xóa lịch sử: hủy hoặc đánh dấu không còn hiệu lực.
- Lỗi trả cho người dùng viết tiếng Việt, nói rõ phải làm gì.
- Tiền là số nguyên VND. Ngày tính theo giờ Việt Nam.
- Thêm chức năng thì thêm test trong `backend/tests/`. Thêm bảng mới thì chạy
  `UPDATE_SCHEMA_SNAPSHOT=1 uv run pytest tests/test_schema_guard.py` và commit snapshot.

## Quy ước frontend (React 19 + TypeScript + Tailwind v4)
- Dùng component có sẵn trong `src/components/ui/`, gọi API qua `src/lib/api.ts`, định dạng số/ngày qua `src/lib/format.ts`.
- Chữ trên màn hình bằng tiếng Việt. Phải có trạng thái đang tải, lỗi, trống. Màn hẹp 375px không tràn ngang.
- Ẩn nút ghi với người không có quyền (máy chủ vẫn phải tự kiểm).

## Trước khi báo xong
```bash
cd backend && uv run pytest
```
```bash
cd frontend && npm run lint && npm run build
```
Dán kết quả thật cho người dùng. Chưa chạy, chưa thử trên trình duyệt thì nói là chưa. Không được nói "xong" khi còn lỗi.
