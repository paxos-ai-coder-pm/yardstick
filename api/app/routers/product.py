from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..product_analytics import CLIENT_EVENTS, EVENTS, FEATURES, metrics, track

router = APIRouter(prefix="/api", tags=["product analytics"])


class ClientEvent(BaseModel):
    name: str = Field(..., max_length=60)
    # A route such as /experiments/12; query strings and fragments are dropped.
    path: str = Field(..., max_length=200, pattern=r"^/[A-Za-z0-9/_\-\[\]]*$")
    session_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9\-]+$")


@router.post("/events", status_code=204)
def record(body: ClientEvent, db: Session = Depends(get_db)):
    """Events sent by the web app. Only page views are accepted; everything else is recorded server-side."""
    if body.name not in CLIENT_EVENTS:
        raise HTTPException(400, f"Unknown event. The web app may send: {', '.join(sorted(CLIENT_EVENTS))}.")
    track(db, body.name, session_id=body.session_id, path=body.path)
    db.commit()


@router.get("/analytics/product")
def product_metrics(db: Session = Depends(get_db)):
    return {**metrics(db), "catalog": EVENTS, "features": list(FEATURES)}
