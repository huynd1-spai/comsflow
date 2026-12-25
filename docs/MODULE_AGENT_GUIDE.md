# COMS-FLOW ERP — module build guide (for the agents building one module each)

> Tài liệu cũ, dùng khi dựng các phân hệ lần đầu. Quy tắc hiện hành ở [AGENTS.md](../AGENTS.md); chỗ nào khác nhau thì theo AGENTS.md.

Product: ERP for e-commerce operations (Vietnamese UI). Stack: FastAPI + SQLAlchemy 2 + PostgreSQL 16 (backend/), React 19 + Vite + TypeScript + Tailwind v4 + TanStack Query (frontend/).
Already built and working: **Finance, Master Data, Orders**. You build ONE of: WMS, Marketing/KOC, Returns, Production, BI. The mindmap items given in your brief are the
only "spec": design sensible, honest, testable features from them (no fake integrations: say clearly when data comes from imported files).

Read first (house style, 15 min): `README.md`; backend `app/routers/orders.py`, `app/routers/masterdata.py`, `app/services/orders.py`, `app/engines/sales_orders.py`,
`app/core/deps.py`, `app/models.py` (roles + `MODULE_ACCESS`), `tests/test_master_orders.py`; frontend `src/components/ui.tsx`, `src/pages/orders/*`, `src/components/orders-*.tsx`,
`src/lib/api.ts`, `src/lib/modules.ts`.

## Ownership — touch only your own files
Yours (create/edit freely): `backend/app/models_<mod>.py`, `backend/app/routers/<mod>.py` (already mounted under `/api/<mod>`), `backend/app/engines/<mod>*.py`,
`backend/app/services/<mod>*.py`, `backend/app/services/<mod>_kpis.py`, `backend/tests/test_<mod>*.py`, `backend/scripts/seed_<mod>.py`,
`frontend/src/pages/<mod>/*.tsx` (stub pages already exist and are already routed — replace their bodies, keep the default export and file names),
`frontend/src/components/<mod>-*.ts(x)`.
NOT yours (other agents work in parallel): `models.py`, `models_inventory.py`, other modules' files, `main.py`, `core/*`, `conftest.py`, `routers/{auth,masterdata,orders,retail,...}.py`,
`ui.tsx`, `Layout.tsx`, `App.tsx`, `lib/api.ts`, `lib/types.ts`, `lib/modules.ts`, finance/master/orders pages. If you truly need a change there, make the smallest additive
change only when it is unavoidable, and list it in your report; otherwise work around it. Never rename/remove things you did not create.

## Backend conventions
* Models: `from .models import WorkspaceScoped, _uuid` + `from .core.db import Base` (the stub `models_<mod>.py` already has the imports). Every table has `workspace_id` (WorkspaceScoped).
  Tables are created by `Base.metadata.create_all` at startup (new tables only). Use unique constraints for natural keys; money as BigInteger VND.
* Auth: `Depends(module_ctx("<mod>"))` for reads, `Depends(module_ctx("<mod>", write=True))` for writes (matrix in `models.MODULE_ACCESS`; roles owner/admin/manager/accountant/warehouse/viewer).
  Always filter by `ctx.workspace_id` and check ownership of referenced ids (tenant isolation — tests must prove it).
* Writes: `audit(db, ctx, "<mod>.action", entity, id, data)`; editable records carry `version` (compare-and-swap): stale version → `HTTPException(409, {"message": ..., "current": <record>})`.
  Validation errors → 422 with `{"message": ..., "errors": [...]}` (Vietnamese messages). Never auto-delete history: cancel/void instead; delete only drafts.
* Business rules live in pure functions (`engines/<mod>.py`, unit-tested without DB); DB glue in `services/<mod>.py`; routers stay thin.
* Reuse: `services/sheets.py` (`read_workbook`, `to_records`, `header_index`) for XLSX/CSV uploads (40 MiB limit, specific error messages, preview before commit when data is created from a file);
  `engines/common.py` (`norm`, `as_num`, `parse_num`, `to_iso_date`, `date_range`, `js_round`); `services/orders.py` (`collect`, unified order rows incl. `status`, `codes`, `ref`),
  Master Data tables (`Product`, `ProductSku`, `Partner` types koc/agency/supplier/carrier/customer, `Warehouse`/`WarehouseLocation`, `Shop`), `models_inventory.StockMovement` + `services/inventory.py`
  (`add_movement`, `stock_levels`, `units_sold`) as the ONLY stock ledger, `routers/pnl._period` to validate date ranges.
* Dates: ISO strings in/out, validate ranges (≤ 400 days). Numbers: JSON ints for VND.
* KPI provider (needed by BI): create `backend/app/services/<mod>_kpis.py` with `kpis(db, ws, d_from, d_to) -> list[dict]` and `alerts(db, ws, d_from, d_to) -> list[dict]`
  — see `app/services/kpi_registry.py` for the exact shape. 4–8 meaningful KPIs and the alerts a manager would want (e.g. overdue items, discrepancies). Must be fast and never raise on empty data.
* Tests (mandatory, `backend/tests/test_<mod>.py`, real PostgreSQL, fixtures `client`, `auth`, `make_user` from conftest): happy path of every workflow, every state transition incl. forbidden ones,
  version conflicts, role matrix (at least one role allowed and one denied per write endpoint family), tenant isolation, validation errors, and each business rule/formula with hand-computed numbers.
  Fix real bugs you find in your own code; do not weaken tests to pass.
* Seed: `backend/scripts/seed_<mod>.py` — standalone httpx script (`--api`, defaults `http://127.0.0.1:8000`, login `demo@example.com` / `demo-pass-123`, see `scripts/seed_demo.py` for the pattern),
  idempotent, creating a believable demo dataset for your module through the public API (it must not need other seed scripts except `seed_demo.py` having run).

## Environment isolation (IMPORTANT — several agents run concurrently)
* Embedded PostgreSQL is already running. Use YOUR databases only (substitute `<mod>`):
  `DATABASE_URL=postgresql+psycopg://postgres@/comsflow_dev_<mod>?host=/Users/macbook/Code/comsflow/backend/.pgdata`
  `TEST_DATABASE_URL=postgresql+psycopg://postgres@/comsflow_test_<mod>?host=/Users/macbook/Code/comsflow/backend/.pgdata`
* Run tests: `cd /Users/macbook/Code/comsflow/backend && TEST_DATABASE_URL=... uv run --python 3.12 pytest -q tests/test_<mod>*.py` (run the full suite once at the end with your test DB too).
* Your own API server for smoke tests: `DATABASE_URL=... uv run --python 3.12 uvicorn app.main:app --port <PORT>` in the background (ports: wms 8101, marketing 8102, returns 8103, production 8104, bi 8105).
  Register a user via `POST /api/auth/register` there (your dev DB is empty). Do NOT use ports 8000/5173 and do not touch the `comsflow` / `comsflow_test` databases.
* Frontend: type-check with `cd /Users/macbook/Code/comsflow/frontend && npx tsc -p tsconfig.app.json --noEmit` until clean. Do NOT run `npm run build`. To look at your pages in a browser: `VITE_API_TARGET=http://127.0.0.1:<PORT> npx vite --port <PORT+100>` (e.g. 8201), open it with your browser tools if available, then stop it.
  Stop every process you started before finishing.

## Frontend conventions
* Replace stub bodies in `src/pages/<mod>/*.tsx` (default exports). Helpers go to `src/components/<mod>-*.tsx|ts`. Types of API payloads: define locally (`<mod>-model.ts`).
* Use the kit in `components/ui.tsx` (Button, Card, PageHeader, Field, Badge, Stat, Spinner, ErrorBox, Notice, Empty, Modal, Table/Td, ChannelBadge) and `lib/format.ts`; data via `lib/api.ts` (`get/post/put/del/upload`) + TanStack Query (`['<mod>', ...]` keys; invalidate on mutations).
  The global period comes from `usePeriod()` and is already shown in the top bar — do NOT render another period picker. Hide write actions unless `useAuth().workspace.can.modules.<mod>.write` and show a "Bạn chỉ có quyền xem" Notice.
* Vietnamese labels, accessible forms (label/aria), loading/error/empty states, destructive actions behind a confirm dialog that says what is kept/deleted, numbers right-aligned (`num`, `fmtNum`/`fmtVnd`), no horizontal overflow at 375px width (tables scroll via `Table`).
  Show server 4xx messages (`ApiError.message` / `.errors`). Honest wording: say "tạm tính", "từ file đã nhập", "chưa có kết nối API" where it applies.
* Operational screens (scanning, receiving, inspection) must be keyboard-first: autofocus the input, Enter submits, clear + refocus after each action, big clear success/error feedback (colour + text, optionally a short beep via WebAudio), recent-activity list.

## Definition of done
Backend tests green on your test DB; `tsc` clean; every page in your module works end-to-end against your own API server (smoke-tested via curl and, if possible, in a browser); KPI provider + seed script written;
no files outside your ownership changed except documented additive ones; processes stopped. Final report: files created, endpoints list, design decisions/assumptions the product owner should review, bugs you found in shared code
(file:line), what you could NOT verify.
