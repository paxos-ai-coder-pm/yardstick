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
from .routers import analysis, catalog, dashboard, experiments, integrations, optimize, playground, system
from .routers import finance as finance_router
from .seed.base import seed_base
from .seed.demo import seed_demo
from .failures import backfill

logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}')
log = logging.getLogger("yardstick")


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
    allow_methods=["*"],
    allow_headers=["*"],
)

# Simple in-memory rate limit per client: 120 requests a minute for mutating calls.
_hits: dict[str, list[float]] = {}


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    # The calculator recomputes as sliders move; it reads data and changes nothing, so it isn't limited.
    if request.method in ("POST", "PUT", "DELETE") and request.url.path not in ("/api/finance/model",
                                                                                 "/api/reports/preview"):
        import time

        key = request.client.host if request.client else "?"
        now = time.monotonic()
        hits = [t for t in _hits.get(key, []) if now - t < 60]
        if len(hits) >= 120:
            return JSONResponse({"detail": "Too many requests. Try again in a minute."}, status_code=429)
        hits.append(now)
        _hits[key] = hits
    return await call_next(request)


for r in (system.router, catalog.router, playground.router, experiments.router, dashboard.router, analysis.router,
          finance_router.router, integrations.router, optimize.router):
    app.include_router(r)
