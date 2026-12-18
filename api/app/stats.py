"""Statistical methods named in the spec's statistics section, and nothing else.

- Bootstrap 95% confidence intervals on headline metrics.
- Paired comparisons on shared tasks: a paired permutation test for quality scores and
  McNemar's exact test for success rates.
- Fewer than MIN_PAIRED_TASKS shared tasks: "insufficient sample", never "significant".

Every result carries the name of its method so the UI and reports can show it.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from math import comb

import numpy as np

ALPHA = 0.05
MIN_PAIRED_TASKS = 10
BOOTSTRAP_RESAMPLES = 2000
EXACT_PERMUTATION_MAX = 16  # enumerate all 2^n sign flips up to this many pairs
PERMUTATIONS = 20_000

BOOTSTRAP_METHOD = f"95% bootstrap confidence interval ({BOOTSTRAP_RESAMPLES:,} resamples, percentile method)"


def bootstrap_ci(values: list[float], n: int = BOOTSTRAP_RESAMPLES, seed: int = 0) -> tuple[float, float] | None:
    """95% bootstrap CI of the mean."""
    if len(values) < 2:
        return None
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    if np.isin(arr, (0.0, 1.0)).all():
        # 0/1 outcomes (success): the mean of a resample is Binomial(n, p) / n, which gives the same
        # bootstrap distribution without building an n-by-resamples index matrix.
        means = rng.binomial(len(arr), arr.mean(), size=n) / len(arr)
    else:
        means = arr[rng.integers(0, len(arr), size=(n, len(arr)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def bootstrap_ratio_ci(numer: list[float], denom: list[float], n: int = BOOTSTRAP_RESAMPLES,
                       seed: int = 0) -> tuple[float, float] | None:
    """95% bootstrap CI of sum(numer) / sum(denom), resampling attempts together.

    Used for cost per successful task: numer = cost of each attempt, denom = 1 if it
    succeeded. Resamples with no successes are dropped; if more than half are, there is
    no reliable interval."""
    if len(numer) < 2 or len(numer) != len(denom):
        return None
    rng = np.random.default_rng(seed)
    a, b = np.asarray(numer, dtype=float), np.asarray(denom, dtype=float)
    idx = rng.integers(0, len(a), size=(n, len(a)))
    num, den = a[idx].sum(axis=1), b[idx].sum(axis=1)
    ok = den > 0
    if ok.sum() < n / 2:
        return None
    lo, hi = np.percentile(num[ok] / den[ok], [2.5, 97.5])
    return float(lo), float(hi)


def bootstrap_percentile_ci(values: list[float], q: float, n: int = BOOTSTRAP_RESAMPLES,
                            seed: int = 0) -> tuple[float, float] | None:
    """95% bootstrap CI of the q-th percentile (for P50 latency)."""
    if len(values) < 2:
        return None
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    stats = np.percentile(arr[rng.integers(0, len(arr), size=(n, len(arr)))], q, axis=1)
    lo, hi = np.percentile(stats, [2.5, 97.5])
    return float(lo), float(hi)


def paired_permutation_test(diffs: list[float], seed: int = 0) -> dict:
    """Two-sided paired permutation (sign-flip) test of mean difference = 0."""
    d = np.asarray(diffs, dtype=float)
    n = len(d)
    if n == 0:
        return {"p_value": None, "exact": True, "permutations": 0}
    observed = abs(d.mean())
    if n <= EXACT_PERMUTATION_MAX:
        signs = np.array(list(itertools.product((1.0, -1.0), repeat=n)))
        means = np.abs((signs * d).mean(axis=1))
        p = float(np.mean(means >= observed - 1e-12))
        return {"p_value": p, "exact": True, "permutations": len(signs)}
    rng = np.random.default_rng(seed)
    signs = rng.choice((1.0, -1.0), size=(PERMUTATIONS, n))
    means = np.abs((signs * d).mean(axis=1))
    p = float((np.sum(means >= observed - 1e-12) + 1) / (PERMUTATIONS + 1))
    return {"p_value": p, "exact": False, "permutations": PERMUTATIONS}


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar test: binomial test of b vs c discordant pairs at p = 0.5."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n
    return float(min(1.0, p))


def _verdict(p: float | None, tasks: int) -> str:
    if tasks < MIN_PAIRED_TASKS:
        return "insufficient sample"
    if p is None:
        return "not testable"
    return "significant" if p < ALPHA else "not significant"


def paired_tests(baseline_runs: list[dict], candidate_runs: list[dict]) -> dict:
    """Compare a candidate arm with the baseline on the tasks both attempted.

    Quality: per-task mean quality (over repetitions) for each arm, differences tested with a
    paired permutation test. Success: attempts paired by (task, repetition), tested with
    McNemar's exact test. Only headline-graded attempts count (no local or self-judging judge).
    """
    def usable(r):
        return r["status"] in ("succeeded", "failed") and r["grading_confidence"] not in (
            "judge_low_confidence", "self_judged", "grading_failed")

    bq, cq = defaultdict(list), defaultdict(list)
    # Several attempts can share a (task, repetition) when runs are pooled from more than one
    # experiment. Keep them all, in experiment order, and pair the n-th with the n-th, instead of
    # letting a later one overwrite an earlier one.
    b_by, c_by = defaultdict(list), defaultdict(list)
    order = lambda r: (r.get("experiment_id") or 0, r.get("id") or 0)  # noqa: E731
    for r in sorted(filter(usable, baseline_runs), key=order):
        if r["quality_score"] is not None:
            bq[r["task_id"]].append(r["quality_score"])
        b_by[(r["task_id"], r.get("repetition", 1))].append(bool(r["success"]))
    for r in sorted(filter(usable, candidate_runs), key=order):
        if r["quality_score"] is not None:
            cq[r["task_id"]].append(r["quality_score"])
        c_by[(r["task_id"], r.get("repetition", 1))].append(bool(r["success"]))
    bs, cs = {}, {}
    for k in set(b_by) & set(c_by):
        for i, (x, y) in enumerate(zip(b_by[k], c_by[k])):
            bs[(*k, i)], cs[(*k, i)] = x, y

    q_tasks = sorted(set(bq) & set(cq))
    diffs = [float(np.mean(cq[t]) - np.mean(bq[t])) for t in q_tasks]
    perm = paired_permutation_test(diffs)
    quality = {
        "method": "Paired permutation test, two-sided, on per-task mean quality ("
                  + (f"exact over all {perm['permutations']:,} sign flips" if perm["exact"]
                     else f"{perm['permutations']:,} random sign flips") + ")",
        "pairs": len(q_tasks),
        "tasks": len(q_tasks),
        "mean_diff": float(np.mean(diffs)) if diffs else None,
        "diff_ci": bootstrap_ci(diffs),
        "diff_ci_method": BOOTSTRAP_METHOD,
        "p_value": perm["p_value"],
        "verdict": _verdict(perm["p_value"], len(q_tasks)),
    }

    keys = sorted(set(bs) & set(cs))
    b = sum(1 for k in keys if bs[k] and not cs[k])  # baseline passed, candidate failed
    c = sum(1 for k in keys if cs[k] and not bs[k])
    p = mcnemar_exact(b, c) if keys else None
    s_tasks = len({k[0] for k in keys})
    success = {
        "method": "McNemar's exact test, two-sided, on attempts paired by task and repetition",
        "pairs": len(keys),
        "tasks": s_tasks,
        "baseline_only": b,
        "candidate_only": c,
        "both": sum(1 for k in keys if bs[k] and cs[k]),
        "neither": sum(1 for k in keys if not bs[k] and not cs[k]),
        "diff": (c - b) / len(keys) if keys else None,
        "p_value": p,
        "verdict": _verdict(p, s_tasks),
    }
    return {"quality": quality, "success": success, "alpha": ALPHA, "min_tasks": MIN_PAIRED_TASKS}


# ---------------------------------------------------------------- relative improvement on shared tasks

LOWER_IS_BETTER = {"cost_per_success": True, "cost_per_attempt": True, "latency_p95": True, "latency_p50": True,
                   "success_rate": False, "quality": False}


def metric_value(runs: list[dict], metric: str) -> float | None:
    """A headline metric over a list of run dicts (attempted runs only)."""
    att = [r for r in runs if r["status"] in ("succeeded", "failed")]
    if not att:
        return None
    if metric == "success_rate":
        return float(np.mean([1.0 if r["success"] else 0.0 for r in att]))
    if metric == "quality":
        q = [r["quality_score"] for r in att if r["quality_score"] is not None]
        return float(np.mean(q)) if q else None
    if metric in ("latency_p95", "latency_p50"):
        lat = [r["latency_ms"] for r in att if r["latency_ms"] is not None]
        return float(np.percentile(lat, 95 if metric == "latency_p95" else 50)) if lat else None
    costs = [r["cost_usd"] for r in att]
    if any(c is None for c in costs):
        return None
    if metric == "cost_per_attempt":
        return float(sum(costs)) / len(att)
    wins = sum(1 for r in att if r["success"])
    return float(sum(costs)) / wins if wins else None


UNRELIABLE_GRADES = ("judge_low_confidence", "self_judged", "grading_failed")


def _eligible(r: dict) -> bool:
    return r["status"] in ("succeeded", "failed") and r.get("grading_confidence") not in UNRELIABLE_GRADES


def paired_improvement(base_runs: list[dict], cand_runs: list[dict], metric: str, n: int = BOOTSTRAP_RESAMPLES,
                       seed: int = 0) -> dict:
    """Relative improvement of the candidate over the baseline on the tasks both ran, in percent
    (positive = better, whichever direction the metric runs), with a 95% bootstrap CI from
    resampling shared tasks together. Runs are the dicts analytics.load_runs returns."""
    lower = LOWER_IS_BETTER[metric]
    bt, ct = {}, {}
    # Only attempts that were actually run and reliably graded count, so cancelled or unrun tasks
    # (and self- or locally-judged grades) can't make a task look shared.
    for r in filter(_eligible, base_runs):
        bt.setdefault(r["task_id"], []).append(r)
    for r in filter(_eligible, cand_runs):
        ct.setdefault(r["task_id"], []).append(r)
    shared = sorted(set(bt) & set(ct))

    def imp(task_ids):
        b = metric_value([r for t in task_ids for r in bt[t]], metric)
        c = metric_value([r for t in task_ids for r in ct[t]], metric)
        if b is None or c is None or b == 0:
            return None
        return ((b - c) / b if lower else (c - b) / b) * 100

    point = imp(shared) if shared else None
    ci = None
    if len(shared) >= 2 and point is not None:
        rng = np.random.default_rng(seed)
        draws = []
        for _ in range(n):
            v = imp([shared[i] for i in rng.integers(0, len(shared), len(shared))])
            if v is not None:
                draws.append(v)
        if len(draws) >= n / 2:
            lo, hi = np.percentile(draws, [2.5, 97.5])
            ci = (float(lo), float(hi))
    return {"metric": metric, "improvement_pct": point, "ci": ci, "tasks": len(shared),
            "insufficient_sample": len(shared) < MIN_PAIRED_TASKS,
            "baseline": metric_value([r for t in shared for r in bt[t]], metric) if shared else None,
            "candidate": metric_value([r for t in shared for r in ct[t]], metric) if shared else None,
            "method": f"Relative change on {len(shared)} shared tasks with a 95% bootstrap confidence interval "
                      f"({n:,} resamples of tasks, percentile method). Positive means better."}
