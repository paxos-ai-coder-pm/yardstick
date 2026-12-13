"""Reference data every install needs. Idempotent: safe to run on every start."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents.architectures import BUILTINS
from ..models import AgentConfiguration, BenchmarkTask, Dataset, Organization, Project, Provider, User
from ..providers import PROVIDER_CATALOG
from .tasks import TASKS

DATASET_NAME = "Yardstick Core Benchmark"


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
