# COMS-FLOW ERP

**Làm chung dự án:** đọc [CONTRIBUTING.md](CONTRIBUTING.md) (cài đặt, quy trình) và [AGENTS.md](AGENTS.md) (quy tắc cho AI). Logic từng phân hệ: [docs/README.md](docs/README.md).

Web app rebuilt from the *ComsFlow Finance ERP* PRD/SRS V1.8.0 (`ComsFlow_PRD_SRS_V180.zip`) and the baseline source in the shared Drive folder
(`legacy-tiktok-engine.js`, `shopee-provisional.js`, SQL 001/002).

| Layer | Stack |
|---|---|
| Frontend | React 19 + Vite + TypeScript, Tailwind v4, TanStack Query, Recharts |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3 |
| Database | PostgreSQL 16 |

## Scope of V1

The ERP map (8 modules) is the navigation shell and **all eight modules are built**. Finance follows the PRD/SRS; the other seven are designed
from the ERP mindmap (no spec was provided), so treat their business rules as proposals to review. Each module has its own tests, KPI provider
(`app/services/<module>_kpis.py`) and demo seed (`backend/scripts/seed_<module>.py`). Build notes: `docs/MODULE_AGENT_GUIDE.md`.

| Module | Routes | What it does |
|---|---|---|
| Finance | `/finance/*` | P&L TikTok/Shopee/Retail, cost by sale unit, expenses, reports, cash book, reconciliation |
| Master Data | `/master/*` | products & SKUs, shops, warehouses, partners (KOC/Agency/NCC/DVVC/customers), accounts & roles |
| Orders | `/orders/*` | unified order list/sync across channels, wholesale & internal orders |
| WMS | `/wms/*` | parcel scanning, shipment list/import, handover to carriers, dispatch reconciliation, staff & shifts, stats |
| Marketing / KOC | `/marketing/*` | KOC & TikTok accounts, campaigns/bookings, content, samples, payments, budget, ROI |
| Returns | `/returns/*` | import expected returns, receiving, inspection, aftercare (restock/claims), return-rate reports |
| Production | `/production/*` | forecast, production orders, goods receipts, auto reorder, supplier history, sales analysis, stock ledger |
| BI & admin | `/bi/*` | cross-module dashboard, department KPI targets, anomaly alerts, audit log, export/import, API keys + read-only public API |

The stock ledger (`stock_movements`) is shared: Production receipts and Returns restocks write to it; sales outflow is recorded by
"Đồng bộ xuất bán" (Production > Tồn kho).

**Master Data** (`/master/*`, `routers/masterdata.py`): products & SKUs (linked to Finance cost structures; shows which products still have no
cost), shops/channels, warehouses & locations, partners (KOC / Agency / NCC / DVVC / wholesale customers), accounts & roles, and a
landing page for cost/fee configuration (which stays in Finance).

**Orders** (`/orders/*`, `routers/orders.py`, `services/orders.py`): one list across TikTok, Shopee (synced from the imported files — there is
no marketplace API yet), Retail (edited in Finance) and the new wholesale / internal orders (draft → confirmed → completed, cancel keeps
history, version-checked edits). The overview flags product codes seen in orders but missing in Master Data and can create them.

Roles are defined once in `app/models.py` (`MODULE_ACCESS`) and reach the UI through `/auth/me → can.modules`.

| Role | Finance | Master Data | Orders | WMS | Marketing | Returns | Production | BI |
|---|---|---|---|---|---|---|---|---|
| owner / admin | edit | edit | edit | edit | edit | edit | edit | edit (admin config) |
| manager | – | edit | edit | edit | edit | edit | edit | read |
| accountant | – | read | read | read | read | read | read | read |
| warehouse | – | read | – | edit | – | edit | read | – |
| viewer | – | read | – | – | – | – | – | – |

Only Owner can grant or change the Owner role; a workspace always keeps one Owner. Wholesale/internal orders are **not** in the Finance P&L yet.

Finance: P&L TikTok (BR-01, manual day backfill BR-09), P&L Shopee (BR-02), Bán lẻ (BR-04), cost by sale unit (BR-03),
fixed/variable expenses with VAT and channel allocation (BR-05..08), data centre (import / overlap-safe upsert / delete with tombstone),
saved + lockable reports, cash book / budgets / goals, alerts, basic payout↔bank reconciliation.

## Run it

```bash
# 1. database — pick ONE
docker compose up -d db                      # Postgres 16 on :5432 (user/pass/db = comsflow)
#   or, without Docker, an embedded Postgres inside the venv:
cd backend && uv run python scripts/dev_db.py

# 2. backend  (http://127.0.0.1:8000, docs at /docs)
cd backend
cp .env.example .env                         # edit DATABASE_URL if you used dev_db.py (see the URL it prints)
uv sync
uv run uvicorn app.main:app --reload
uv run python scripts/seed_demo.py           # optional: demo@example.com / demo-pass-123

# 3. frontend (http://localhost:5173, proxies /api to :8000)
cd frontend && npm install && npm run dev
```

Tests: `cd backend && uv run pytest` (needs `TEST_DATABASE_URL`, a database with `test` in its name: every test empties it; engines + API on real PostgreSQL).
`docker-compose.yml` was written but **not run** (Docker Desktop did not start in the build session); the embedded Postgres path was used and verified.
Type-check/build the UI: `cd frontend && npm run build`.

## How the spec maps to the code

| Spec | Where |
|---|---|
| FR-AUTH-01 server-side Owner/Admin gate | `app/core/deps.py` (`finance_ctx`) — role re-read from DB on every request |
| FR-COST-01..04, BR-03 | `app/engines/variant_cost.py` |
| FR-TT-*, BR-01, BR-09 | `app/engines/tiktok.py` (port of the legacy engine) |
| FR-SP-*, BR-02 | `app/engines/shopee.py` (port of `shopee-provisional.js`) |
| FR-RET-*, BR-04 | `app/engines/retail.py`, `app/routers/retail.py` |
| FR-EXP-*, BR-05..08 | `app/engines/expenses.py`, `app/services/finance.py` |
| FR-IMP-*, FR-DEL-* | `app/routers/imports.py` + trigger `comsflow_guard_deleted_import` |
| FR-RPT-02/03, AC-20 | `app/routers/reports.py` + trigger `comsflow_guard_closed_snapshot` (`app/core/triggers.py`) |
| AC-01…AC-20 | `backend/tests/` (`test_variant_cost`, `test_retail`, `test_expenses`, `test_tiktok_shopee`, `test_api`) |

## Decisions that differ from the baseline (please review)

* **Architecture.** The baseline is a browser-only SPA with IndexedDB + Supabase. Here the formulas run on the server and PostgreSQL is the
  source of truth, so the offline sync layer (IndexedDB, CAS queue, tombstone replication to devices) is replaced by plain REST with
  `version` compare-and-swap on editable records (409 on conflict, AC-12).
* **Data model.** Typed tables for orders, expenses, snapshots, costs; imported platform rows live in `fact_rows` (JSONB payload, natural key
  `workspace/channel/kind/key`) — the same idea as the baseline `finance_records`, so re-imports update instead of duplicating.
* **Locking provisional reports.** Shopee/Bán lẻ/“all” provisional reports cannot be closed (as in the baseline). For TikTok the baseline had
  no guard; here it needs an explicit `acknowledge_provisional`. Needs owner sign-off (SRS §12).
* **Fixed expenses** by days/GMV/orders/shirts require an end date (otherwise they silently became a one-day cost).
* **GMV/orders/shirts allocation over a longer expense period** is spread over eligible days of the viewed slice and scaled by the share of
  days in view; the SRS wording (BR-07) is ambiguous, covered by `test_fixed_*`.
* **MIU68 legacy policy** is data (`legacy_policy` on the cost structure) with a colour/size vocabulary; unknown names are never priced.

## Not built yet

A direct marketplace/carrier API connection (files or manual entry; the one exception is TikTok Shop read through the third-party TikToday service); schema migrations — new tables appear on startup but
changed columns are NOT migrated (`create_all` never alters existing tables: reset or hand-migrate the dev DB after pulling model changes, add
Alembic before production); Shopee “báo cáo đã xử lý” input (FR-SP-02 second branch); TikTok settled / returns / order-file parsers for
full reconciliation (only payout↔bank matching exists); Alembic migrations (tables are created with `create_all` + SQL triggers at startup);
object storage for original files (stored on local disk under `backend/uploads/`); fine-grained roles beyond Owner/Admin; backup/restore JSON.
