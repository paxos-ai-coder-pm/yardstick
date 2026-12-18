from __future__ import annotations

import asyncio
import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, session_scope
from ..experiments.pricing import (
    BudgetExceeded,
    cost_of,
    current_price,
    get_budget,
    record_spend,
    reserve_spend,
    worst_case_input_tokens,
)
from ..models import AuditLog, PlaygroundRun, SavedPrompt
from ..providers import CompletionRequest, ProviderError, get_provider

router = APIRouter(prefix="/api/playground", tags=["playground"])


class Target(BaseModel):
    provider_key: str
    model_id: str


class PlaygroundBody(BaseModel):
    targets: list[Target] = Field(min_length=1, max_length=4)
    system_prompt: str = Field("", max_length=20_000)
    user_prompt: str = Field(min_length=1, max_length=50_000)
    temperature: float = Field(0.2, ge=0, le=2)
    max_tokens: int = Field(512, ge=1, le=8192)
    top_p: float | None = Field(None, gt=0, le=1)
    context_window: int | None = Field(None, ge=256)
    timeout_s: float = Field(180, ge=5, le=1800)
    max_retries: int = Field(1, ge=0, le=5)
    reasoning_effort: str | None = None
    tool_permissions: list[str] = []
    execution_budget_usd: float = Field(0.10, ge=0, le=100)
    confirm: bool = False


async def _call(t: Target, body: PlaygroundBody, price) -> dict:
    provider = get_provider(t.provider_key)
    req = CompletionRequest(model=t.model_id, user_prompt=body.user_prompt, system_prompt=body.system_prompt,
                            temperature=body.temperature, max_tokens=body.max_tokens, top_p=body.top_p,
                            timeout_s=body.timeout_s, reasoning_effort=body.reasoning_effort)
    attempt = 0
    while True:
        attempt += 1
        try:
            c = await provider.complete(req)
            cost = cost_of(price, c.input_tokens, c.output_tokens, c.cached_input_tokens)
            return {"ok": True, "text": c.text, "input_tokens": c.input_tokens, "output_tokens": c.output_tokens,
                    "latency_ms": c.latency_ms, "cost_usd": cost, "attempts": attempt}
        except ProviderError as e:
            if e.retryable and attempt <= body.max_retries:
                await asyncio.sleep(min(2**attempt, 8))
                continue
            return {"ok": False, "error": str(e), "failure_type": e.failure_type, "attempts": attempt,
                    "input_tokens": 0, "output_tokens": 0, "latency_ms": 0, "cost_usd": 0.0}


@router.post("/run")
async def run(body: PlaygroundBody, db: Session = Depends(get_db)):
    prices = [current_price(db, t.provider_key, t.model_id) for t in body.targets]
    unpriced = [f"{t.provider_key}/{t.model_id}" for t, p in zip(body.targets, prices) if p is None]
    if unpriced:
        raise HTTPException(409, {"message": "No price is set for " + ", ".join(unpriced)
                                  + ". Enter one in Settings before running a paid model."})
    tin = worst_case_input_tokens(body.system_prompt, body.user_prompt)
    est = sum(cost_of(p, tin, body.max_tokens) or 0 for p in prices)
    b = get_budget(db)
    if est > body.execution_budget_usd:
        raise HTTPException(409, {"message": f"Worst-case cost ${est:.4f} is over this run's ${body.execution_budget_usd:.2f} budget."})
    if est > b.confirm_threshold_usd and not body.confirm:
        raise HTTPException(409, {"message": f"Worst-case cost ${est:.2f} needs confirmation.", "needs_confirmation": True,
                                  "estimate_usd": est})
    # Hold the worst case against the monthly cap, together with any experiment calls running now.
    try:
        hold = reserve_spend(est)
    except BudgetExceeded:
        raise HTTPException(409, {"message": "This run would go over the monthly budget cap."}) from None
    try:
        results = await asyncio.gather(*(_call(t, body, p) for t, p in zip(body.targets, prices)))
        out = []
        with session_scope() as s:
            for t, r in zip(body.targets, results):
                pr = PlaygroundRun(provider_key=t.provider_key, model_id=t.model_id,
                                   config=body.model_dump(exclude={"targets", "confirm"}), output=r.get("text", ""),
                                   error=r.get("error"), input_tokens=r["input_tokens"],
                                   output_tokens=r["output_tokens"], latency_ms=r["latency_ms"], cost_usd=r["cost_usd"])
                s.add(pr)
                s.flush()
                record_spend(s, r["cost_usd"], "playground")
                out.append({"id": pr.id, **t.model_dump(), **r,
                            "price_verified": None if current_price(s, t.provider_key, t.model_id) is None
                            else current_price(s, t.provider_key, t.model_id).verified})
    finally:
        hold.release()  # session_scope has committed the actual costs by now
    return {"results": out}


@router.get("/runs")
def runs(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.execute(select(PlaygroundRun).order_by(PlaygroundRun.id.desc()).limit(min(limit, 500))).scalars()
    return [{"id": r.id, "provider_key": r.provider_key, "model_id": r.model_id, "output": r.output, "error": r.error,
             "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "latency_ms": r.latency_ms,
             "cost_usd": r.cost_usd, "config": r.config, "created_at": r.created_at.isoformat()} for r in rows]


@router.get("/runs/export")
def export(format: str = "json", db: Session = Depends(get_db)):
    data = runs(500, db)
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        cols = ["id", "created_at", "provider_key", "model_id", "input_tokens", "output_tokens", "latency_ms",
                "cost_usd", "error", "output"]
        w.writerow(cols)
        for r in data:
            w.writerow([r[c] for c in cols])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=playground-runs.csv"})
    return Response(json.dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=playground-runs.json"})


class SaveBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    config: dict


def saved_dict(c: SavedPrompt) -> dict:
    return {"id": c.id, "name": c.name, "version": c.version, "config": c.config, "created_at": c.created_at.isoformat()}


@router.get("/configs")
def configs(db: Session = Depends(get_db)):
    return [saved_dict(c) for c in db.execute(select(SavedPrompt).order_by(SavedPrompt.name,
                                                                           SavedPrompt.version.desc())).scalars()]


@router.post("/configs")
def save(body: SaveBody, db: Session = Depends(get_db)):
    """Saving under an existing name creates a new version."""
    version = (db.execute(select(func.max(SavedPrompt.version)).where(SavedPrompt.name == body.name)).scalar_one() or 0) + 1
    c = SavedPrompt(name=body.name, version=version, config=body.config)
    db.add(c)
    db.flush()
    db.add(AuditLog(action="playground.save", entity="playground_config", entity_id=c.id, details={"version": version}))
    db.commit()
    return saved_dict(c)


@router.post("/configs/{cid}/duplicate")
def duplicate(cid: int, db: Session = Depends(get_db)):
    src = db.get(SavedPrompt, cid)
    if src is None:
        raise HTTPException(404, "Configuration not found")
    return save(SaveBody(name=f"{src.name} (copy)", config=src.config), db)
