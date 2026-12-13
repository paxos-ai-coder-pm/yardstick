"""Model pricing and the budget ledger.

Unknown prices are None and are never treated as zero. Local providers have no
API fee, which is a known zero, not a missing price.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AppSetting, BudgetLedger, Model, ModelPricing, Provider

LOCAL_PROVIDERS = {"lmstudio", "custom", "mock"}


@dataclass
class Price:
    input_per_mtok: float
    output_per_mtok: float
    verified: bool
    source_note: str
    cached_input_per_mtok: float | None = None


def current_price(db: Session, provider_key: str, model_id: str) -> Price | None:
    if provider_key in LOCAL_PROVIDERS:
        return Price(0.0, 0.0, True, "Local model: no API fee")
    row = db.execute(
        select(ModelPricing)
        .join(Model, Model.id == ModelPricing.model_id)
        .join(Provider, Provider.id == Model.provider_id)
        .where(Provider.key == provider_key, Model.model_id == model_id)
        .order_by(ModelPricing.effective_date.desc(), ModelPricing.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None or row.input_per_mtok is None or row.output_per_mtok is None:
        return None
    return Price(row.input_per_mtok, row.output_per_mtok, row.verified, row.source_note, row.cached_input_per_mtok)


def cost_of(price: Price | None, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0) -> float | None:
    """API fee. Cached input tokens are part of input_tokens; they're billed at the cached
    rate when the provider has one, otherwise at the full input rate."""
    if price is None:
        return None
    cached = min(cached_input_tokens or 0, input_tokens) if price.cached_input_per_mtok is not None else 0
    return ((input_tokens - cached) * price.input_per_mtok + cached * (price.cached_input_per_mtok or 0)
            + output_tokens * price.output_per_mtok) / 1_000_000


@dataclass
class Budget:
    experiment_cap_usd: float
    monthly_cap_usd: float
    confirm_threshold_usd: float


def get_budget(db: Session) -> Budget:
    s = get_settings()
    row = db.get(AppSetting, "budget")
    v = row.value if row else {}
    return Budget(
        float(v.get("experiment_cap_usd", s.experiment_cap_usd)),
        float(v.get("monthly_cap_usd", s.monthly_cap_usd)),
        float(v.get("confirm_threshold_usd", s.confirm_threshold_usd)),
    )


def month_key(when: datetime | None = None) -> str:
    return (when or datetime.now(UTC)).strftime("%Y-%m")


def month_spend(db: Session, month: str | None = None) -> float:
    return float(
        db.execute(select(func.coalesce(func.sum(BudgetLedger.amount_usd), 0.0)).where(
            BudgetLedger.month == (month or month_key()))).scalar_one()
    )


def experiment_spend(db: Session, experiment_id: int) -> float:
    return float(
        db.execute(select(func.coalesce(func.sum(BudgetLedger.amount_usd), 0.0)).where(
            BudgetLedger.experiment_id == experiment_id)).scalar_one()
    )


def record_spend(db: Session, amount: float | None, source: str, experiment_id: int | None = None,
                 run_id: int | None = None) -> None:
    if not amount:
        return
    db.add(BudgetLedger(experiment_id=experiment_id, run_id=run_id, source=source, amount_usd=amount,
                        month=month_key()))
