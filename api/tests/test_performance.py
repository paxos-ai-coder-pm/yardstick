"""Performance tests (`pytest -m perf`): API response times on a database of several thousand runs.

The demo runs (about 1,300) are copied four times, giving about 6,300 runs. Traces aren't copied.
Budgets are generous enough for a shared CI runner on SQLite; PROGRESS.md records local timings.
"""

import time

import numpy as np
import pytest
from sqlalchemy import func, select, text

from app.db import session_scope
from app.models import ExperimentRun
from app.stats import bootstrap_ci

BUDGET_S = {
    "/api/dashboard?source=demo": 3.0,
    "/api/experiments?source=demo": 1.0,
    "/api/traces?source=demo": 1.0,
    "/api/failures?source=demo": 2.0,
    "/api/evaluations?source=demo": 2.0,
    "/api/costs?source=demo": 2.0,
    "/api/summary?source=demo": 3.0,
}


def test_binary_bootstrap_matches_resampling():
    """The 0/1 shortcut in bootstrap_ci gives the same interval as resampling, within noise."""
    vals = [1.0] * 70 + [0.0] * 30
    rng = np.random.default_rng(1)
    arr = np.asarray(vals)
    means = arr[rng.integers(0, 100, size=(20000, 100))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    got = bootstrap_ci(vals)
    assert abs(got[0] - lo) < 0.02 and abs(got[1] - hi) < 0.02


def _multiply_demo_runs(copies: int) -> int:
    with session_scope() as db:
        cols = [c.name for c in ExperimentRun.__table__.columns if c.name != "id"]
        for k in range(1, copies + 1):
            sel = ", ".join(f"repetition + {k * 1000}" if c == "repetition" else c for c in cols)
            db.execute(text(f"INSERT INTO experiment_runs ({', '.join(cols)}) "
                            f"SELECT {sel} FROM experiment_runs WHERE data_source = 'demo' AND repetition < 1000"))
        return db.execute(select(func.count()).select_from(ExperimentRun)).scalar_one()


@pytest.mark.perf
def test_api_response_times_on_thousands_of_runs(client):
    from app.seed.demo import seed_demo

    with session_scope() as db:
        seed_demo(db)
    total = _multiply_demo_runs(4)
    assert total > 5000
    timings = {}
    for path, budget in BUDGET_S.items():
        client.get(path)  # warm up
        start = time.perf_counter()
        r = client.get(path)
        timings[path] = time.perf_counter() - start
        assert r.status_code == 200, path
    print("\nresponse times on", total, "runs:", {p: f"{t * 1000:.0f} ms" for p, t in timings.items()})
    slow = {p: t for p, t in timings.items() if t > BUDGET_S[p]}
    assert not slow, f"over budget: {slow}"
