"""Reference data every install needs. Idempotent: safe to run on every start."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents.architectures import BUILTINS
from ..models import (
    AgentConfiguration,
    BenchmarkTask,
    Dataset,
    Model,
    ModelPricing,
    Organization,
    Project,
    Provider,
    User,
)
from ..providers import PROVIDER_CATALOG
from .tasks import TASKS

DATASET_NAME = "Yardstick Core Benchmark"

# Seeded prices, USD per million tokens. Marked unverified: confirm on the provider's page.
# DeepSeek charges less off-peak; the peak price is used so estimates err high.
SEED_PRICES = [
    ("deepseek", "deepseek-flash", 0.30, 1.20, 0.006),
    ("deepseek", "deepseek-v4-pro", 1.32, 3.96, 0.044),
]
PRICE_SOURCE = ("Peak price from api-docs.deepseek.com/quick_start/pricing, read 2026-12-12. "
                "Off-peak is half. Confirm before relying on it.")


def seed_base(db: Session) -> None:
    if db.execute(select(Organization).limit(1)).first() is None:
        org = Organization(name="Local workspace")
        db.add(org)
        db.flush()
        db.add(User(organization_id=org.id, name="Local user"))
        db.add(Project(organization_id=org.id, name="Default project"))

    for p in PROVIDER_CATALOG:
        row = db.execute(select(Provider).where(Provider.key == p["key"])).scalar_one_or_none()
        if row is None:
            db.add(Provider(key=p["key"], name=p["name"], kind=p["kind"], is_local=p["is_local"]))

    for arch, (name, spec) in BUILTINS.items():
        row = db.execute(
            select(AgentConfiguration).where(AgentConfiguration.name == name, AgentConfiguration.builtin.is_(True))
        ).scalar_one_or_none()
        if row is None:
            db.add(AgentConfiguration(name=name, architecture=arch, version=1, spec=spec, builtin=True))

    db.flush()
    for prov_key, model_id, inp, out, cached in SEED_PRICES:
        prov = db.execute(select(Provider).where(Provider.key == prov_key)).scalar_one()
        model = db.execute(select(Model).where(Model.provider_id == prov.id, Model.model_id == model_id)).scalar_one_or_none()
        if model is None:
            model = Model(provider_id=prov.id, model_id=model_id, display_name=model_id)
            db.add(model)
            db.flush()
        if not model.prices:
            db.add(ModelPricing(model_id=model.id, input_per_mtok=inp, output_per_mtok=out,
                                cached_input_per_mtok=cached, verified=False, source_note=PRICE_SOURCE,
                                effective_date=date(2026, 12, 12)))

    ds = db.execute(select(Dataset).where(Dataset.name == DATASET_NAME, Dataset.version == 1)).scalar_one_or_none()
    if ds is None:
        ds = Dataset(name=DATASET_NAME, version=1, source="builtin",
                     description="30 original tasks across 12 categories. 25 are graded deterministically; "
                                 "7 are held out for validation.")
        db.add(ds)
        db.flush()
        for t in TASKS:
            db.add(BenchmarkTask(dataset_id=ds.id, **t))
    db.flush()
