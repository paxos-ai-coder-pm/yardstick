from __future__ import annotations

import asyncio
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..experiments.pricing import LOCAL_PROVIDERS, current_price, get_budget, month_spend
from ..models import AppSetting, AuditLog, Model, ModelPricing, Provider
from ..providers import PROVIDER_CATALOG, default_live, get_provider, set_custom_base_url

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """The API answers; also whether the background worker is alive and the queue is moving, since
    a stalled worker doesn't stop the API from answering."""
    from ..experiments.worker import WORKER_STATE
    from ..models import Job

    enabled = get_settings().worker_enabled
    try:
        counts = dict(db.execute(select(Job.status, func.count()).where(Job.status.in_(("queued", "running")))
                                 .group_by(Job.status)).all())
        queue = {"queued": counts.get("queued", 0), "running": counts.get("running", 0)}
        db_ok = True
    except Exception:  # noqa: BLE001
        queue, db_ok = None, False
    worker = {"enabled": enabled, "running": WORKER_STATE["running"], "last_poll": WORKER_STATE["last_poll"],
              "last_error": WORKER_STATE["last_error"], "consecutive_errors": WORKER_STATE["consecutive_errors"]}
    healthy = db_ok and (not enabled or (WORKER_STATE["running"] and WORKER_STATE["consecutive_errors"] == 0))
    return {"ok": True, "healthy": healthy, "database": db_ok, "worker": worker, "queue": queue}


def key_status() -> dict:
    s = get_settings()
    return {"anthropic": bool(s.anthropic_api_key), "openai": bool(s.openai_api_key),
            "deepseek": bool(s.deepseek_api_key),
            "gemini": bool(s.gemini_api_key), "lmstudio": True, "custom": True}


async def provider_health(key: str) -> tuple[bool, str]:
    try:
        return await asyncio.wait_for(get_provider(key).health(), timeout=6)
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:200] or type(e).__name__


@router.get("/providers")
async def providers(db: Session = Depends(get_db)):
    keys = key_status()
    rows = {p.key: p for p in db.execute(select(Provider)).scalars()}
    async def check(p: dict) -> tuple[bool, str]:
        if not p["is_local"] and not keys.get(p["key"]):
            return False, "No API key"
        if p["key"] == "custom" and not (rows.get("custom") and rows["custom"].base_url):
            return False, "No custom endpoint configured"
        return await provider_health(p["key"])

    checks = await asyncio.gather(*(check(p) for p in PROVIDER_CATALOG))
    out = []
    for p, (ok, msg) in zip(PROVIDER_CATALOG, checks):
        row = rows.get(p["key"])
        models = []
        if row:
            for m in row.models:
                price = current_price(db, p["key"], m.model_id)
                models.append({"model_id": m.model_id, "display_name": m.display_name, "kind": m.kind,
                               "price": None if price is None else price.__dict__})
        out.append({**p, "credentials": keys.get(p["key"], False), "reachable": ok, "status": msg,
                    "models": models, "base_url": row.base_url if row else None})
    return out


class CustomEndpoint(BaseModel):
    base_url: str = Field(pattern=r"^https?://")


@router.put("/providers/custom")
def set_custom(body: CustomEndpoint, db: Session = Depends(get_db)):
    row = db.execute(select(Provider).where(Provider.key == "custom")).scalar_one()
    row.base_url = body.base_url.rstrip("/")
    set_custom_base_url(row.base_url)
    db.add(AuditLog(action="provider.custom_url", entity="provider", entity_id=row.id, details={"url": row.base_url}))
    db.commit()
    return {"ok": True}


@router.post("/providers/{key}/discover")
async def discover(key: str, db: Session = Depends(get_db)):
    prov = db.execute(select(Provider).where(Provider.key == key)).scalar_one_or_none()
    if prov is None:
        raise HTTPException(404, "Unknown provider")
    try:
        found = await asyncio.wait_for(get_provider(key).list_models(), timeout=15)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not list models from {prov.name}: {e}") from e
    existing = {m.model_id: m for m in prov.models}
    for m in found:
        if m.model_id not in existing:
            db.add(Model(provider_id=prov.id, model_id=m.model_id, display_name=m.display_name, kind=m.kind,
                         context_window=m.context_window))
    db.commit()
    return {"discovered": [m.__dict__ for m in found]}


@router.get("/models")
def models(db: Session = Depends(get_db)):
    out = []
    for m, p in db.execute(select(Model, Provider).join(Provider)).all():
        price = current_price(db, p.key, m.model_id)
        out.append({"provider_key": p.key, "provider": p.name, "model_id": m.model_id, "kind": m.kind,
                    "is_local": p.key in LOCAL_PROVIDERS, "price": None if price is None else price.__dict__})
    return out


class BudgetBody(BaseModel):
    experiment_cap_usd: float = Field(ge=0, le=10_000)
    monthly_cap_usd: float = Field(ge=0, le=100_000)
    confirm_threshold_usd: float = Field(ge=0, le=10_000)


@router.get("/settings/budget")
def get_budget_route(db: Session = Depends(get_db)):
    b = get_budget(db)
    return {**b.__dict__, "month_spend_usd": month_spend(db)}


@router.put("/settings/budget")
def put_budget(body: BudgetBody, db: Session = Depends(get_db)):
    row = db.get(AppSetting, "budget")
    if row is None:
        db.add(AppSetting(key="budget", value=body.model_dump()))
    else:
        row.value = body.model_dump()
    db.add(AuditLog(action="settings.budget", entity="settings", details=body.model_dump()))
    db.commit()
    return get_budget_route(db)


class PriceBody(BaseModel):
    provider_key: str
    model_id: str
    input_per_mtok: float = Field(ge=0, le=1000)
    output_per_mtok: float = Field(ge=0, le=1000)
    # Price of cached input tokens, when the provider discounts them. Omitted: no cached rate.
    cached_input_per_mtok: float | None = Field(None, ge=0, le=1000)
    verified: bool = False
    source_note: str = "Entered by user"
    effective_date: date | None = None


@router.get("/pricing")
def pricing(db: Session = Depends(get_db)):
    rows = db.execute(select(ModelPricing, Model, Provider).join(Model, Model.id == ModelPricing.model_id)
                      .join(Provider, Provider.id == Model.provider_id)
                      .order_by(ModelPricing.effective_date.desc())).all()
    return [{"id": pr.id, "provider_key": p.key, "model_id": m.model_id, "input_per_mtok": pr.input_per_mtok,
             "output_per_mtok": pr.output_per_mtok,
             "cached_input_per_mtok": pr.cached_input_per_mtok, "verified": pr.verified, "source_note": pr.source_note,
             "effective_date": pr.effective_date.isoformat()} for pr, m, p in rows]


@router.post("/pricing")
def add_price(body: PriceBody, db: Session = Depends(get_db)):
    if body.provider_key in LOCAL_PROVIDERS:
        raise HTTPException(400, "Local models have no API fee; their running costs are estimated separately.")
    prov = db.execute(select(Provider).where(Provider.key == body.provider_key)).scalar_one_or_none()
    if prov is None:
        raise HTTPException(404, "Unknown provider")
    model = db.execute(select(Model).where(Model.provider_id == prov.id, Model.model_id == body.model_id)).scalar_one_or_none()
    if model is None:
        model = Model(provider_id=prov.id, model_id=body.model_id, display_name=body.model_id)
        db.add(model)
        db.flush()
    db.add(ModelPricing(model_id=model.id, input_per_mtok=body.input_per_mtok, output_per_mtok=body.output_per_mtok,
                        cached_input_per_mtok=body.cached_input_per_mtok, verified=body.verified, source_note=body.source_note,
                        effective_date=body.effective_date or date.today()))
    db.add(AuditLog(action="pricing.add", entity="model", entity_id=model.id, details=body.model_dump(mode="json")))
    db.commit()
    return {"ok": True}


@router.get("/mode")
async def mode(db: Session = Depends(get_db)):
    s = get_settings()
    custom_url = db.execute(select(Provider.base_url).where(Provider.key == "custom")).scalar_one_or_none()
    live = default_live()
    lm_ok, lm_msg = (False, "Not checked") if s.deepseek_api_key else await provider_health("lmstudio")
    return {
        "anthropic_key": bool(s.anthropic_api_key),
        "deepseek_key": bool(s.deepseek_api_key),
        "lmstudio_reachable": lm_ok,
        "lmstudio_status": lm_msg,
        # Any provider that can run: a hosted key (DeepSeek, Anthropic, OpenAI, Gemini), a configured
        # custom endpoint, or a reachable LM Studio. The server still checks the selected provider.
        "live_available": bool(s.deepseek_api_key or s.anthropic_api_key or s.openai_api_key or s.gemini_api_key
                               or custom_url) or lm_ok,
        "providers_available": {"deepseek": bool(s.deepseek_api_key), "anthropic": bool(s.anthropic_api_key),
                                "openai": bool(s.openai_api_key), "gemini": bool(s.gemini_api_key),
                                "custom": bool(custom_url), "lmstudio": lm_ok},
        "default_provider": live["provider_key"],
        "default_model": live["model_id"],
        "default_judge": live["judge"],
        "default_local_model": s.default_local_model,
        "default_local_judge": s.default_local_judge,
    }
