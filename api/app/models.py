"""Database models.

Phase 1 built the entities the MVP needs; Phase 2 adds failure analyses, saved
financial scenarios and reports. Entities for later phases (human reviews,
imported runs) get their tables in the phase that uses them.

Every run carries a data_source of "live", "demo" or "imported" so the three
kinds of data never mix.
"""

from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(50), unique=True)  # lmstudio, anthropic, openai, ...
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(50))  # openai_compatible | anthropic | gemini
    base_url: Mapped[str | None] = mapped_column(String(500))
    is_local: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    models: Mapped[list["Model"]] = relationship(back_populates="provider")


class Model(Base):
    __tablename__ = "models"
    __table_args__ = (UniqueConstraint("provider_id", "model_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))
    model_id: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="llm")  # llm | embedding
    context_window: Mapped[int | None] = mapped_column(Integer)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    provider: Mapped[Provider] = relationship(back_populates="models")
    prices: Mapped[list["ModelPricing"]] = relationship(back_populates="model", order_by="ModelPricing.effective_date")


class ModelPricing(Base):
    """Price history. The newest row by effective_date is the current price.

    input/output prices are USD per million tokens. None means "unknown",
    which is never treated as zero.
    """

    __tablename__ = "model_pricing"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"))
    input_per_mtok: Mapped[float | None] = mapped_column(Float)
    output_per_mtok: Mapped[float | None] = mapped_column(Float)
    cached_input_per_mtok: Mapped[float | None] = mapped_column(Float)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source_note: Mapped[str] = mapped_column(String(500), default="")
    effective_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    model: Mapped[Model] = relationship(back_populates="prices")


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="builtin")  # builtin | upload
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    tasks: Mapped[list["BenchmarkTask"]] = relationship(back_populates="dataset", order_by="BenchmarkTask.task_key")


class BenchmarkTask(Base):
    __tablename__ = "benchmark_tasks"
    __table_args__ = (UniqueConstraint("dataset_id", "task_key"), Index("ix_task_category", "category"))
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"))
    task_key: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50))
    difficulty: Mapped[str] = mapped_column(String(20))
    input_data: Mapped[str] = mapped_column(Text, default="")
    reference_answer: Mapped[str] = mapped_column(Text, default="")
    expected_outcome: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")
    eval_method: Mapped[str] = mapped_column(String(30))
    eval_config: Mapped[dict] = mapped_column(JSON, default=dict)
    split: Mapped[str] = mapped_column(String(10), default="dev")  # dev | holdout
    max_time_s: Mapped[int] = mapped_column(Integer, default=600)
    max_cost_usd: Mapped[float] = mapped_column(Float, default=0.25)
    dataset: Mapped[Dataset] = relationship(back_populates="tasks")

    @property
    def deterministic(self) -> bool:
        return self.eval_method != "judge"


class AgentConfiguration(Base):
    """A versioned agent architecture. `spec` holds roles, stages and models."""

    __tablename__ = "agent_configurations"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    architecture: Mapped[str] = mapped_column(String(30))  # single | two | four | eight | custom
    version: Mapped[int] = mapped_column(Integer, default=1)
    spec: Mapped[dict] = mapped_column(JSON)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"))
    # repetitions, concurrency, max_cost_usd, quality_threshold, max_time_s,
    # task_ids, constraints, metrics, seed, inference params
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # draft | queued | running | paused | completed | cancelled | failed | budget_exhausted
    data_source: Mapped[str] = mapped_column(String(10), default="live")
    # For imported experiments: "lolo" or "9to5". None for Yardstick's own.
    source_system: Mapped[str | None] = mapped_column(String(20))
    estimate: Mapped[dict | None] = mapped_column(JSON)
    confirmed_cost_usd: Mapped[float | None] = mapped_column(Float)
    judge_model: Mapped[str | None] = mapped_column(String(200))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    status_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arms: Mapped[list["ExperimentArm"]] = relationship(back_populates="experiment", order_by="ExperimentArm.id")
    dataset: Mapped[Dataset] = relationship()


class ExperimentArm(Base):
    """One configuration under test: an agent architecture plus a model."""

    __tablename__ = "experiment_arms"
    id: Mapped[int] = mapped_column(primary_key=True)
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"))
    agent_configuration_id: Mapped[int] = mapped_column(ForeignKey("agent_configurations.id"))
    provider_key: Mapped[str] = mapped_column(String(50))
    model_id: Mapped[str] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(200))
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    # Snapshot of the agent configuration at experiment creation, for reproducibility.
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    experiment: Mapped[Experiment] = relationship(back_populates="arms")
    agent_configuration: Mapped[AgentConfiguration] = relationship()


class ExperimentRun(Base):
    """One execution of one task by one arm, for one repetition."""

    __tablename__ = "experiment_runs"
    __table_args__ = (
        UniqueConstraint("experiment_id", "arm_id", "task_id", "repetition"),
        Index("ix_run_exp_status", "experiment_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"))
    arm_id: Mapped[int] = mapped_column(ForeignKey("experiment_arms.id"))
    task_id: Mapped[int] = mapped_column(ForeignKey("benchmark_tasks.id"))
    repetition: Mapped[int] = mapped_column(Integer)
    order_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # pending | running | succeeded | failed | budget_exhausted | cancelled
    data_source: Mapped[str] = mapped_column(String(10), default="live")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None] = mapped_column(Float)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float)  # None = unpriced
    cost_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[bool | None] = mapped_column(Boolean)
    quality_score: Mapped[float | None] = mapped_column(Float)
    # deterministic | judge_independent | judge_low_confidence | self_judged | grading_failed
    grading_confidence: Mapped[str | None] = mapped_column(String(30))
    failure_type: Mapped[str | None] = mapped_column(String(50))
    error: Mapped[str | None] = mapped_column(Text)
    final_output: Mapped[str | None] = mapped_column(Text)
    # Imported runs: where they came from, and how they're paid for. "subscription" runs have
    # no metered cost (cost_usd stays None); reported_cost_usd is the list-price figure the
    # source tool printed, kept for information only and never added to spend.
    source_system: Mapped[str | None] = mapped_column(String(20))
    external_id: Mapped[str | None] = mapped_column(String(200), index=True)
    cost_basis: Mapped[str] = mapped_column(String(20), default="metered")  # metered | subscription
    reported_cost_usd: Mapped[float | None] = mapped_column(Float)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    arm: Mapped[ExperimentArm] = relationship()
    task: Mapped[BenchmarkTask] = relationship()
    traces: Mapped[list["ExecutionTrace"]] = relationship(back_populates="run", order_by="ExecutionTrace.step_index")
    evaluations: Mapped[list["EvaluationResult"]] = relationship(back_populates="run")
    analysis: Mapped["FailureAnalysis | None"] = relationship(back_populates="run", uselist=False)


class ExecutionTrace(Base):
    """One agent step inside a run: what went in, what came out, what it cost."""

    __tablename__ = "execution_traces"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("experiment_runs.id"), index=True)
    agent_role: Mapped[str] = mapped_column(String(50))
    stage_index: Mapped[int] = mapped_column(Integer)
    step_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))  # completed | failed
    model: Mapped[str] = mapped_column(String(200))
    depends_on: Mapped[list] = mapped_column(JSON, default=list)
    input_messages: Mapped[list] = mapped_column(JSON, default=list)
    output: Mapped[str] = mapped_column(Text, default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str | None] = mapped_column(Text)
    failure_type: Mapped[str | None] = mapped_column(String(50))
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # One entry per provider call: timing, tokens, outcome, error. Retry history.
    attempt_log: Mapped[list] = mapped_column(JSON, default=list)
    # Offsets from the start of the run, for the timeline. None on runs recorded before Phase 2.
    started_offset_ms: Mapped[float | None] = mapped_column(Float)
    finished_offset_ms: Mapped[float | None] = mapped_column(Float)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run: Mapped[ExperimentRun] = relationship(back_populates="traces")


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("experiment_runs.id"), index=True)
    method: Mapped[str] = mapped_column(String(30))
    dimension: Mapped[str] = mapped_column(String(50))
    score: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    confidence: Mapped[str] = mapped_column(String(30), default="deterministic")
    evaluator_model: Mapped[str | None] = mapped_column(String(200))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    run: Mapped[ExperimentRun] = relationship(back_populates="evaluations")


class BudgetLedger(Base):
    """Actual spend, written as each paid call completes."""

    __tablename__ = "budget_ledger"
    __table_args__ = (Index("ix_ledger_month", "month"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    experiment_id: Mapped[int | None] = mapped_column(ForeignKey("experiments.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("experiment_runs.id"))
    source: Mapped[str] = mapped_column(String(20))  # experiment | playground | judge
    amount_usd: Mapped[float] = mapped_column(Float)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    """Background work. The worker claims queued jobs; running jobs left over
    from a crash are re-queued at startup."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SavedPrompt(Base):
    """A saved, versioned playground configuration."""

    __tablename__ = "playground_configs"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    config: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlaygroundRun(Base):
    __tablename__ = "playground_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_key: Mapped[str] = mapped_column(String(50))
    model_id: Mapped[str] = mapped_column(String(200))
    config: Mapped[dict] = mapped_column(JSON)
    output: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OptimizationRecommendation(Base):
    """A recommendation. Demo ones are seeded; live ones come from the optimization engine
    (app/optimizer.py), built from measured experiment results."""

    __tablename__ = "optimization_recommendations"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    current_configuration: Mapped[str] = mapped_column(Text)
    recommended_configuration: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_cost_reduction_pct: Mapped[float | None] = mapped_column(Float)
    expected_quality_impact: Mapped[str] = mapped_column(String(200), default="")
    expected_latency_impact: Mapped[str] = mapped_column(String(200), default="")
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    uncertainty: Mapped[str] = mapped_column(String(300), default="")
    risks: Mapped[str] = mapped_column(Text, default="")
    validation_experiment: Mapped[str] = mapped_column(Text, default="")
    data_source: Mapped[str] = mapped_column(String(10), default="demo")
    # Phase 3 engine fields. `evidence` holds measured facts only; `predicted` holds projections.
    strategy: Mapped[str | None] = mapped_column(String(50))
    predicted: Mapped[dict] = mapped_column(JSON, default=dict)
    constraints_check: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | validating | validated | rejected | dismissed
    validation_experiment_id: Mapped[int | None] = mapped_column(ForeignKey("experiments.id"))
    analysis_id: Mapped[str | None] = mapped_column(String(40), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FailureAnalysis(Base):
    """Why a run failed. `observed` and the rule-based cause come only from recorded data
    (errors, grader output, traces). `ai_explanation` is model-written and kept apart."""

    __tablename__ = "failure_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("experiment_runs.id"), unique=True)
    failure_type: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(20))  # provider | runner | grader | judge | communication
    agent_role: Mapped[str | None] = mapped_column(String(50))
    stage_index: Mapped[int | None] = mapped_column(Integer)
    location: Mapped[str] = mapped_column(String(300), default="")
    observed: Mapped[list] = mapped_column(JSON, default=list)  # evidence lines, each from recorded data
    probable_cause: Mapped[str] = mapped_column(Text, default="")
    corrective_action: Mapped[str] = mapped_column(Text, default="")
    classifier_version: Mapped[int] = mapped_column(Integer, default=1)
    ai_explanation: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(String(200))
    ai_cost_usd: Mapped[float | None] = mapped_column(Float)
    ai_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    run: Mapped[ExperimentRun] = relationship(back_populates="analysis")


class FinancialScenario(Base):
    """A saved set of ROI assumptions, tied to the experiment whose measurements it uses."""

    __tablename__ = "financial_scenarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    experiment_id: Mapped[int | None] = mapped_column(ForeignKey("experiments.id"))
    baseline_arm_id: Mapped[int | None] = mapped_column(ForeignKey("experiment_arms.id"))
    candidate_arm_id: Mapped[int | None] = mapped_column(ForeignKey("experiment_arms.id"))
    assumptions: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Report(Base):
    """A generated executive report. `content` is the assembled report, so an export always
    matches what was previewed, even if the experiment later changes."""

    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"))
    scenario_id: Mapped[int | None] = mapped_column(ForeignKey("financial_scenarios.id"))
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    data_source: Mapped[str] = mapped_column(String(10), default="live")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AutonomousRun(Base):
    """An autonomous optimization loop: baseline, then one controlled change at a time, kept
    only when the 95% CI of the target metric clears the target. `versions` holds every accepted
    configuration so any can be rolled back to; `iterations` records every attempt."""

    __tablename__ = "autonomous_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # draft | queued | running | stopping | completed | stopped | failed
    goal: Mapped[dict] = mapped_column(JSON, default=dict)
    constraints: Mapped[dict] = mapped_column(JSON, default=dict)
    search_space: Mapped[dict] = mapped_column(JSON, default=dict)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline: Mapped[dict] = mapped_column(JSON, default=dict)
    versions: Mapped[list] = mapped_column(JSON, default=list)
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    iterations: Mapped[list] = mapped_column(JSON, default=list)
    holdout: Mapped[dict | None] = mapped_column(JSON)
    stop_reason: Mapped[str] = mapped_column(Text, default="")
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    spent_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductEvent(Base):
    """A product analytics event: something a user did, or an outcome of it. Demo seeding and imports
    of other tools' history never write these. `actor` is "local" until multi-user auth exists."""

    __tablename__ = "product_events"
    __table_args__ = (Index("ix_product_events_name_at", "name", "occurred_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    actor: Mapped[str] = mapped_column(String(100), default="local")
    session_id: Mapped[str | None] = mapped_column(String(64))
    properties: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
