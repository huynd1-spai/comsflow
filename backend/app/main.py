import asyncio
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from . import (models, models_bi, models_inventory, models_marketing, models_production, models_returns,  # noqa: F401  (register tables)
               models_returns_v25, models_tiktok, models_wms)
from .core import triggers
from .core.config import get_settings
from .core.db import Base, get_engine
from .routers import (auth, bi, cashbook, expenses, imports, inventory, marketing, master, masterdata, orders, pnl, production,
                      reports, retail, tiktok_shop)
from .routers import returns as returns_router
from .routers import returns_v25 as returns_v25_router
from .routers import returns_v25_aftercare as returns_v25_aftercare_router
from .routers import returns_v25_ops as returns_v25_ops_router
from .routers import wms


def init_db(engine=None) -> None:
    eng = engine or get_engine()
    Base.metadata.create_all(eng)
    triggers.install(eng)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = asyncio.create_task(_workshop_loop())
    try:
        yield
    finally:
        task.cancel()


async def _workshop_loop() -> None:
    """Every 5 minutes: read the workshop stock sheet for workspaces whose 22:10 read is due (first check after one minute)."""
    from .core.db import get_session_factory
    from .services import production_workshop

    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(production_workshop.run_due, get_session_factory())
        except Exception:  # noqa: BLE001  a failed read is stored as a failed sync; the loop itself must keep running
            pass
        await asyncio.sleep(300)


def create_app() -> FastAPI:
    app = FastAPI(title="COMS-FLOW ERP API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    for r in (auth.router, master.router, retail.router, expenses.router, imports.router, pnl.router, reports.router, cashbook.router, tiktok_shop.router,
              masterdata.router, orders.router, inventory.router, wms.router, marketing.router, returns_router.router, returns_v25_router.router,
              returns_v25_ops_router.router, returns_v25_aftercare_router.router,
              production.router, bi.router):
        app.include_router(r, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    dist = Path(get_settings().frontend_dist).resolve()
    if (dist / "index.html").is_file():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/") or path == "api":
                raise HTTPException(404, "Not found")
            target = (dist / path).resolve()
            if path and target.is_file() and dist in target.parents:  # static asset (never escapes dist)
                return FileResponse(target)
            return FileResponse(dist / "index.html")  # client-side routes

    return app


app = create_app()
