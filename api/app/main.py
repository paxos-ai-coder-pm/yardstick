from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .db import session_scope
from .experiments.worker import worker_loop
from .routers import analysis, catalog, dashboard, experiments, integrations, optimize, playground, product, system
from .routers import finance as finance_router
from .seed.base import seed_base
from .seed.demo import seed_demo
from .failures import backfill
from .security import SecurityMiddleware, install_log_redaction

logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}')
log = logging.getLogger("yardstick")
install_log_redaction()


def restore_settings() -> None:
    """Settings that live in process memory are reloaded from the database at startup."""
    from sqlalchemy import select

    from .models import Provider
    from .providers import set_custom_base_url

    with session_scope() as db:
        url = db.execute(select(Provider.base_url).where(Provider.key == "custom")).scalar_one_or_none()
    set_custom_base_url(url or None)


def seed() -> None:
    with session_scope() as db:
        seed_base(db)
    if get_settings().seed_demo_data:
        with session_scope() as db:
            if seed_demo(db):
                log.info("created demo data")
    with session_scope() as db:
        n = backfill(db)
        if n:
            log.info("classified %d failed runs", n)


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed()
    restore_settings()
    stop = asyncio.Event()
    task = None
    if get_settings().worker_enabled:
        task = asyncio.create_task(worker_loop(stop))
    yield
    stop.set()
    if task:
        task.cancel()


app = FastAPI(title="Yardstick API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",")],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.add_middleware(SecurityMiddleware)

# Simple in-memory rate limit per client: 120 requests a minute for mutating calls.
_hits: dict[str, list[float]] = {}


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    # The calculator recomputes as sliders move; it reads data and changes nothing, so it isn't limited.
    # Page-view events are tiny and come with every navigation, so they aren't limited either.
    if request.method in ("POST", "PUT", "DELETE") and request.url.path not in ("/api/finance/model",
                                                                                 "/api/reports/preview",
                                                                                 "/api/events"):
        import time

        key = request.client.host if request.client else "?"
        now = time.monotonic()
        if len(_hits) > 1000:  # drop idle clients so the table can't grow without bound
            for k in [k for k, v in _hits.items() if not v or now - v[-1] >= 60]:
                del _hits[k]
        hits = [t for t in _hits.get(key, []) if now - t < 60]
        if len(hits) >= 120:
            return JSONResponse({"detail": "Too many requests. Try again in a minute."}, status_code=429)
        hits.append(now)
        _hits[key] = hits
    return await call_next(request)


for r in (system.router, catalog.router, playground.router, experiments.router, dashboard.router, analysis.router,
          finance_router.router, integrations.router, optimize.router, product.router):
    app.include_router(r)
