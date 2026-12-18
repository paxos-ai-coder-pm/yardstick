"""Assembles an executive report from stored results.

Every number comes from the database or from the financial model's labeled assumptions.
Narrative sentences are filled from those numbers by fixed templates, with no language
model, so a report can't contain a figure that wasn't measured or assumed.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import finance
from ..analytics import comparison, load_runs
from ..experiments.pricing import experiment_spend, get_budget
from ..failures import TAXONOMY, label
from ..models import Experiment, ExperimentRun, FailureAnalysis
from ..stats import ALPHA, MIN_PAIRED_TASKS, paired_tests

ARCH = {"single": "Single agent", "two": "Two agents", "four": "Four agents", "eight": "Eight agents",
        "custom": "Custom workflow"}

SECTIONS = [
    ("executive_summary", "Executive summary"),
    ("business_problem", "Business problem"),
    ("hypothesis", "Experiment hypothesis"),
    ("methodology", "Experimental methodology"),
    ("model_comparison", "Model comparison"),
    ("architecture_comparison", "Agent architecture comparison"),
    ("statistics", "Statistical analysis"),
    ("financial", "Financial analysis"),
    ("failures", "Failure analysis"),
    ("recommendations", "Optimization recommendations"),
    ("annual_savings", "Projected annual savings"),
    ("risks", "Risks and limitations"),
    ("roadmap", "Implementation roadmap"),
]


def usd(v, d: int = 2) -> str:
    if v is None:
        return "not defined"
    if abs(v) < 0.01 and v != 0:
        return f"${v:.4f}"
    return f"-${abs(v):,.{d}f}" if v < 0 else f"${v:,.{d}f}"


def pct(v, d: int = 1) -> str:
    return "—" if v is None else f"{v * 100:.{d}f}%"


def ci(c) -> str:
    return "—" if not c else f"{c[0] * 100:.1f}–{c[1] * 100:.1f}%"


def secs(ms) -> str:
    return "—" if ms is None else f"{ms / 1000:.1f} s"


def pval(p) -> str:
    return "—" if p is None else ("< 0.001" if p < 0.001 else f"{p:.3f}")


def num(v) -> str:
    return "—" if v is None else f"{v:,.0f}"


def _arm_name(a: dict) -> str:
    if a.get("architecture") == "custom" and a.get("label"):
        return a["label"]  # a custom workflow's own name says more than "Custom workflow"
    return f"{ARCH.get(a['architecture'], a['architecture'])} · {a['model']}"


def table(title: str, columns: list[str], rows: list[list], note: str | None = None) -> dict:
    return {"title": title, "columns": columns, "rows": [[("" if c is None else c) for c in r] for r in rows],
            "note": note}


def pick_candidate(cmp: dict) -> dict | None:
    """The configuration the report recommends looking at: among non-baseline arms with
    results, the lowest cost per successful task whose success isn't significantly worse."""
    arms = [a for a in cmp["arms"] if not a["is_baseline"] and a["attempted"]]
    ok = [a for a in arms if not (a.get("tests") and a["tests"]["success"]["verdict"] == "significant"
                                  and (a["tests"]["success"]["diff"] or 0) < 0)]
    pool = [a for a in (ok or arms) if a["cost_per_success"] is not None] or ok or arms
    return min(pool, key=lambda a: (a["cost_per_success"] is None, a["cost_per_success"] or 0)) if pool else None


def build(db: Session, exp: Experiment, inputs: dict) -> dict:
    cmp = comparison(db, exp)
    arms = cmp["arms"]
    by_id = {a["arm_id"]: a for a in arms}
    base = next((a for a in arms if a["is_baseline"]), arms[0] if arms else None)
    cand_id = inputs.get("candidate_arm_id")
    if cand_id is not None and cand_id not in by_id:
        raise ValueError("The candidate configuration is not part of this experiment")
    baseline_mode = inputs.get("baseline", "arm")
    base_id = inputs.get("baseline_arm_id")
    if base_id is not None and baseline_mode != "manual":
        # A saved scenario's exact baseline arm, not the experiment's default baseline.
        if base_id not in by_id:
            raise ValueError("The baseline configuration is not part of this experiment")
        if base_id == cand_id:
            raise ValueError("The candidate and the baseline are the same configuration")
        if base_id != (base or {}).get("arm_id"):
            base = by_id[base_id]
            runs_by_arm: dict[int, list] = {}
            for r in load_runs(db, exp.data_source, {"experiment_id": exp.id}):
                runs_by_arm.setdefault(r["arm_id"], []).append(r)
            # Tests against the chosen baseline, since the stored ones compare with the experiment's own.
            arms = [{**a, "is_baseline": a["arm_id"] == base_id,
                     "tests": None if a["arm_id"] == base_id else paired_tests(runs_by_arm.get(base_id, []),
                                                                               runs_by_arm.get(a["arm_id"], []))}
                    for a in arms]
            by_id = {a["arm_id"]: a for a in arms}
            base = by_id[base_id]
            cmp = {**cmp, "arms": arms}
    cand = (by_id.get(cand_id) if cand_id is not None else None) or pick_candidate(cmp) or base
    fin = None
    if cand is not None and cand["attempted"]:
        fin = finance.model(db, exp, cand["arm_id"], None if baseline_mode == "manual" or cand is base
                            else base["arm_id"], inputs.get("assumptions") or {}, monte_carlo_draws=2000)
    # Cheapest per successful task across every arm with a known cost, kept apart from the recommendation.
    priced = [a for a in arms if a["attempted"] and a["cost_per_success"] is not None and a.get("cost_complete", True)]
    cheapest = min(priced, key=lambda a: a["cost_per_success"]) if priced else None
    runs = list(db.execute(select(ExperimentRun).where(ExperimentRun.experiment_id == exp.id)).scalars())
    attempted = [r for r in runs if r.status in ("succeeded", "failed")]
    failed = [r for r in runs if r.status in ("failed", "budget_exhausted")]
    analyses = {a.run_id: a for a in db.execute(select(FailureAnalysis).where(
        FailureAnalysis.run_id.in_([r.id for r in failed]))).scalars()} if failed else {}
    # Live: the budget ledger (every paid call, including the judge). Demo: the simulated run costs.
    # Imported: work done on a subscription has no metered cost, which is unknown, not zero.
    imported = exp.data_source == "imported"
    if exp.data_source == "live":
        spend = experiment_spend(db, exp.id)
    elif imported:
        known = [r.cost_usd for r in runs if r.cost_usd is not None]
        spend = sum(known) if known and len(known) == len(runs) else None
    else:
        spend = sum(r.cost_usd or 0 for r in runs)
    tasks = len({r.task_id for r in runs})
    demo = exp.data_source == "demo"
    s: dict[str, dict] = {}

    # ---- executive summary
    paras = []
    if demo:
        paras.append("SIMULATED DATA. This report is built from demo runs, not real measurements.")
    paras.append(f"This report covers the experiment \"{exp.name}\": {len(arms)} configuration"
                 f"{'s' if len(arms) != 1 else ''} on {tasks} benchmark task{'s' if tasks != 1 else ''}, "
                 f"{exp.config.get('repetitions', 1)} repetition{'s' if exp.config.get('repetitions', 1) != 1 else ''} "
                 f"each, {len(attempted)} graded runs in total. "
                 + ("These runs were imported from another tool and ran on a subscription, so they have no metered "
                    "cost." if imported and spend is None else
                    f"{'Simulated' if demo else 'Recorded' if imported else 'Measured'} spend was {usd(spend, 4)}"
                    + (", including the judge." if exp.data_source == "live" else ".")))
    if base and base["attempted"]:
        paras.append(f"The baseline, {_arm_name(base)}, succeeded on {pct(base['success_rate'])} of runs "
                     f"(95% CI {ci(base['success_rate_ci'])}) at {usd(base['cost_per_success'], 4)} per successful task.")
    if cand and cand is not base and cand["attempted"]:
        t = cand.get("tests") or {}
        sv = (t.get("success") or {}).get("verdict", "not tested")
        verdict_txt = {"significant": f"a statistically significant difference (McNemar's exact test, p = "
                                      f"{pval(t['success']['p_value'])})",
                       "not significant": f"no statistically significant difference in success (McNemar's exact "
                                          f"test, p = {pval(t['success']['p_value'])})",
                       "insufficient sample": f"too few shared tasks to test (fewer than {MIN_PAIRED_TASKS}), so "
                                              "the difference is indicative only"}.get(sv, "no test result")
        cheaper = cheapest is not None and cand["arm_id"] == cheapest["arm_id"]
        intro = ("The cheapest configuration per successful task" if cheaper and len(arms) > 2 else
                 "The alternative" if len(arms) == 2 else "The alternative analyzed in this report")
        paras.append(f"{intro}, {_arm_name(cand)}, succeeded on {pct(cand['success_rate'])} "
                     f"(95% CI {ci(cand['success_rate_ci'])}) at {usd(cand['cost_per_success'], 4)} per successful "
                     f"task, with {verdict_txt}.")
    if fin:
        r = fin["scenarios"]["base"]
        vol = next(a["value"] for a in fin["assumptions"] if a["key"] == "monthly_volume")
        if r["monthly_savings"] is not None and r["monthly_savings"] < 0:
            paras.append(f"Under the base-case assumptions at {num(vol)} tasks a month, {fin['candidate']['label']} "
                         f"would cost {usd(-r['monthly_savings'])} more a month ({usd(-r['annual_savings'])} a year) "
                         f"than {fin['baseline']['label']}, once failures and review time are counted. These are "
                         "projections that depend on the assumptions listed in the financial analysis.")
        elif r["monthly_savings"] is not None:
            paras.append(f"Under the base-case assumptions at {num(vol)} tasks a month, switching to "
                         f"{fin['candidate']['label']} projects {usd(r['monthly_savings'])} a month "
                         f"({usd(r['annual_savings'])} a year) against {fin['baseline']['label']}, a return on investment "
                         f"of {'not defined' if r['roi_pct'] is None else f'{r['roi_pct']:,.0f}%'} over "
                         f"{next(a['value'] for a in fin['assumptions'] if a['key'] == 'horizon_months')} months. "
                         "These are projections that depend on the assumptions listed in the financial analysis.")
    top = Counter(r.failure_type for r in failed if r.failure_type).most_common(1)
    if top:
        paras.append(f"{len(failed)} of {len(runs)} runs failed; the most common cause was "
                     f"{label(top[0][0]).lower()} ({top[0][1]} run{'s' if top[0][1] != 1 else ''}).")
    kf = [["Configurations", len(arms)], ["Tasks", tasks], ["Graded runs", len(attempted)],
          ["Simulated spend" if demo else "Spend (subscription, not metered)" if imported and spend is None
           else "Recorded spend" if imported else "Measured spend (including judge)",
           "unknown" if spend is None else usd(spend, 4)]]
    if base:
        kf.append(["Baseline success rate", f"{pct(base['success_rate'])} (95% CI {ci(base['success_rate_ci'])})"])
    if cand and cand is not base:
        kf.append(["Alternative success rate", f"{pct(cand['success_rate'])} (95% CI {ci(cand['success_rate_ci'])})"])
    if fin and fin["scenarios"]["base"]["annual_savings"] is not None:
        kf.append(["Projected annual savings (base case)", usd(fin["scenarios"]["base"]["annual_savings"])])
    s["executive_summary"] = {"paragraphs": paras, "tables": [table("Key figures", ["Measure", "Value"], kf)]}

    # ---- business problem, hypothesis
    s["business_problem"] = {"paragraphs": [inputs.get("business_problem") or exp.description
                                            or "No business problem was entered for this report."]}
    s["hypothesis"] = {"paragraphs": [exp.hypothesis or "No hypothesis was recorded for this experiment."]}

    # ---- methodology
    cfg = exp.config or {}
    params = cfg.get("params", {})
    judge = cfg.get("judge")
    methods = Counter(r.task.eval_method for r in runs)
    budget = get_budget(db)
    s["methodology"] = {
        "paragraphs": [
            f"Dataset: {exp.dataset.name if exp.dataset else '—'} ({cfg.get('split', 'dev')} split). "
            f"Each configuration ran the same {tasks} tasks {cfg.get('repetitions', 1)} time(s). Run order was "
            + ("randomized with recorded seed " + str(cfg.get("seed")) if cfg.get("randomize", True) else "fixed")
            + f", concurrency {cfg.get('concurrency', 1)}.",
            "Grading: " + ", ".join(f"{label(m).lower() if m in TAXONOMY else m.replace('_', ' ')} ({n} runs)"
                                    for m, n in methods.items())
            + ". Deterministic graders check exact answers, numbers, JSON schemas, SQL results, required content "
              "and unit tests run in an isolated container. Open-ended tasks are scored by an LLM judge"
            + (f" ({judge['model_id']}, a different model from those under test)" if judge else "")
            + ". Runs graded by a local or self-judging model are excluded from headline success and quality.",
            f"Inference settings: temperature {params.get('temperature', 0.2)}, max tokens per agent call "
            f"{params.get('max_tokens', 512)}, up to {params.get('max_retries', 2)} retries on transient errors. "
            f"Budget caps: {usd(budget.experiment_cap_usd)} per experiment, {usd(budget.monthly_cap_usd)} per month.",
            f"Statistics: 95% bootstrap confidence intervals on headline metrics; each configuration is compared "
            f"with the baseline on shared tasks using a paired permutation test (quality) and McNemar's exact test "
            f"(success), at α = {ALPHA}. Fewer than {MIN_PAIRED_TASKS} shared tasks is reported as an insufficient "
            "sample and never called significant.",
        ],
        "tables": [table("Configurations", ["Configuration", "Provider", "Model", "Agents", "Baseline"],
                         [[_arm_name(a), a["provider"], a["model"],
                           len(((next(x for x in exp.arms if x.id == a["arm_id"]).config_snapshot or {}).get("spec")
                                or {}).get("roles", [])) or 1,
                           "yes" if a["is_baseline"] else ""] for a in arms])],
    }

    # ---- comparisons
    cols = ["Configuration", "Success rate (95% CI)", "Quality (95% CI)", "Cost / success (95% CI)",
            "P50 / P95 latency", "Tokens", "Failure rate", "Runs"]

    def arm_row(a):
        cps_ci = a.get("cost_per_success_ci")
        return [_arm_name(a) + (" (baseline)" if a["is_baseline"] else ""),
                f"{pct(a['success_rate'])} ({ci(a['success_rate_ci'])})",
                "—" if a["quality"] is None else f"{a['quality'] * 100:.0f} ({ci(a['quality_ci'])})",
                f"{usd(a['cost_per_success'], 4)}" + (f" ({usd(cps_ci[0], 4)}–{usd(cps_ci[1], 4)})" if cps_ci else ""),
                f"{secs(a['latency_p50_ms'])} / {secs(a['latency_p95_ms'])}",
                num(a["input_tokens"] + a["output_tokens"]), pct(a["failure_rate"], 0), a["attempted"]]

    models = sorted({a["model"] for a in arms})
    s["model_comparison"] = {
        "paragraphs": ([f"All configurations used {models[0]}, so this experiment does not compare models; see the "
                        "architecture comparison."] if len(models) == 1 else
                       [f"{len(models)} models were compared on the same tasks."]),
        "tables": [table("By model", cols, [arm_row(a) for a in sorted(arms, key=lambda a: a["model"])],
                         note="Means with 95% bootstrap confidence intervals.")] if len(models) > 1 else [],
    }
    archs = sorted({a["architecture"] for a in arms})
    s["architecture_comparison"] = {
        "paragraphs": ([f"All configurations used the {ARCH.get(archs[0], archs[0]).lower()} architecture."]
                       if len(archs) == 1 else
                       [f"{len(archs)} agent architectures were compared on the same tasks."]),
        "tables": [table("By configuration", cols, [arm_row(a) for a in arms],
                         note="Means with 95% bootstrap confidence intervals; cost per success CI resamples attempts.")],
    }

    # ---- statistics
    rows = []
    for a in arms:
        t = a.get("tests")
        if not t:
            continue
        q, sc = t["quality"], t["success"]
        rows.append([_arm_name(a), "Quality", q["tasks"],
                     "—" if q["mean_diff"] is None else f"{q['mean_diff'] * 100:+.1f} pts",
                     ci(q["diff_ci"]).replace("%", " pts") if q["diff_ci"] else "—", pval(q["p_value"]), q["verdict"],
                     q["method"]])
        rows.append([_arm_name(a), "Success", sc["tasks"],
                     "—" if sc["diff"] is None else f"{sc['diff'] * 100:+.1f} pts",
                     f"{sc['candidate_only']} vs {sc['baseline_only']} discordant", pval(sc["p_value"]), sc["verdict"],
                     sc["method"]])
    s["statistics"] = {
        "paragraphs": [cmp["method"]] + ([] if rows else ["There is only one configuration, so nothing was tested."]),
        "tables": [table("Each configuration against the baseline",
                         ["Configuration", "Metric", "Shared tasks", "Difference", "Interval / pairs", "p-value",
                          "Verdict", "Method"], rows)] if rows else [],
    }

    # ---- financial
    if fin:
        r = fin["result"]
        kinds = fin["kinds"]
        fr = [[k.replace("_", " ").capitalize().replace("Roi pct", "ROI").replace("Tco", "TCO"),
               (f"{r[k]:,.0f}%" if k.endswith("pct") and r[k] is not None else
                f"{r[k]:.1f} months" if k == "payback_months" and r[k] is not None else
                f"{num(r[k])} tasks/month" if k == "break_even_volume" and r[k] is not None else
                usd(r[k], 4 if k.startswith("cost_per") else 2)),
               kinds.get(k, ""), fin["result"]["reasons"].get(k, "")]
              for k in ("monthly_opex_baseline", "monthly_opex_candidate", "annual_opex_baseline",
                        "annual_opex_candidate", "monthly_savings", "annual_savings", "cost_reduction_pct",
                        "investment", "payback_months", "roi_pct", "break_even_volume", "tco_baseline",
                        "tco_candidate", "cost_per_attempt", "cost_per_success")]
        ar = [[a["label"], a["value"] if a["value"] is not None else "measured", a["unit"], a["source"],
               a["description"]] for a in fin["assumptions"]]
        mc = fin["monte_carlo"]
        mc_p = []
        if mc.get("available") and mc.get("monthly_savings"):
            ms = mc["monthly_savings"]
            mc_p.append(f"Monte Carlo ({mc['draws']:,} draws): monthly savings P5 {usd(ms['p5'])}, median "
                        f"{usd(ms['p50'])}, P95 {usd(ms['p95'])}; probability of positive savings "
                        f"{pct(mc['prob_positive_savings'], 0)}. {mc['method']}")
        sens = [[x["label"], f"{x['low']} / {x['high']}", usd(x["savings_low"]), usd(x["savings_high"]),
                 usd(x["savings_swing"])] for x in fin["sensitivity"][:8]]
        comp = (fin["candidate"].get("components") or {})
        crow = [["Input tokens", num(comp.get("input_tokens")), "measured", "billed"],
                ["Output tokens (includes reasoning)", num(comp.get("output_tokens")), "measured", "billed"],
                ["Cached input tokens", num(comp.get("cached_tokens")), "measured", "of which, within input"],
                ["Reasoning tokens", num(comp.get("reasoning_tokens")), "measured", "of which, within output"],
                ["API requests", num(comp.get("api_requests")), "measured", "count"],
                ["Failed executions", usd(comp.get("failed_cost"), 4), "measured", "of which, within API cost"],
                ["Retries", usd(comp.get("retry_cost"), 4), "measured", "of which, within API cost"],
                ["Agent communication", usd(comp.get("communication_cost"), 4), "estimated",
                 "of which: upstream outputs re-sent as input"],
                ["Evaluation (judge)", usd(comp.get("judge_cost"), 4), "measured", "separate from API cost"],
                ["Total API cost", usd(comp.get("total_api_cost"), 4), "measured", "sum of runs"]]
        s["financial"] = {
            "paragraphs": [f"Candidate: {fin['candidate']['label']}. Baseline: {fin['baseline']['label']}. "
                           "'Measured' values come from this experiment's runs, 'estimated' values apply measured "
                           "unit costs to the assumptions at the chosen volume, and 'projected' values extend them "
                           "over time or to other volumes."] + fin["warnings"] + mc_p,
            "tables": [table("Results", ["Measure", "Value", "Kind", "Note"], fr),
                       table("Cost components of the candidate (measured experiment)", ["Component", "Value", "Kind", "Relation"], crow),
                       table("Assumptions", ["Assumption", "Value", "Unit", "Source", "Meaning"], ar),
                       table("Sensitivity of monthly savings", ["Assumption", "Low / high", "Savings at low",
                                                                "Savings at high", "Swing"], sens,
                             note=fin["sensitivity_method"]),
                       table("Formulas", ["Measure", "Formula"], [[k, v] for k, v in fin["formulas"].items()])],
        }
    else:
        s["financial"] = {"paragraphs": ["No graded runs yet, so there is nothing to model."]}

    # ---- failures
    by_type = Counter(r.failure_type or "unclassified" for r in failed)
    by_agent = Counter((analyses[r.id].agent_role or "(evaluation)") if r.id in analyses else "(unclassified)"
                       for r in failed)
    examples = []
    for r in sorted(failed, key=lambda r: r.id)[:6]:
        a = analyses.get(r.id)
        examples.append([r.id, r.task.task_key, _arm_name({"architecture": r.arm.agent_configuration.architecture,
                                                            "model": r.arm.model_id}),
                         label(r.failure_type), a.location if a else "", (a.observed[0] if a and a.observed else r.error) or ""])
    s["failures"] = {
        "paragraphs": [f"{len(failed)} of {len(runs)} runs failed ({pct(len(failed) / len(runs) if runs else None)}). "
                       "Each failure is classified by fixed rules from recorded evidence: provider errors, each "
                       "agent's step record, grader output and judge scores."] if runs else ["No runs yet."],
        "tables": ([table("By type", ["Failure type", "Runs", "Meaning", "Corrective action"],
                          [[label(k) if k != "unclassified" else "Unclassified", v, TAXONOMY.get(k, ("", "", ""))[1],
                            TAXONOMY.get(k, ("", "", ""))[2]] for k, v in by_type.most_common()]),
                    table("By agent", ["Agent", "Failed runs"], [[k.replace("_", " "), v] for k, v in by_agent.most_common()]),
                    table("Examples", ["Run", "Task", "Configuration", "Type", "Where", "Evidence"], examples)]
                   if failed else []),
    }

    # ---- recommendations
    recs = []
    if cand and cand is not base and base:
        t = cand.get("tests") or {}
        sv = (t.get("success") or {}).get("verdict")
        if base["cost_per_success"] and cand["cost_per_success"] is not None and cand["cost_per_success"] < base["cost_per_success"]:
            cut = (base["cost_per_success"] - cand["cost_per_success"]) / base["cost_per_success"]
            if sv == "insufficient sample":
                recs.append(f"{_arm_name(cand)} costs {pct(cut, 0)} less per successful task than the baseline, but "
                            f"the experiment has fewer than {MIN_PAIRED_TASKS} shared tasks. Re-run on at least "
                            f"{MIN_PAIRED_TASKS} tasks before switching.")
            elif sv == "significant" and (t["success"]["diff"] or 0) < 0:
                recs.append(f"{_arm_name(cand)} is cheaper per success but succeeds significantly less often; keep the "
                            "baseline unless failures are cheap to handle.")
            else:
                recs.append(f"Consider {_arm_name(cand)}: {pct(cut, 0)} lower cost per successful task than the "
                            f"baseline, with no significant loss in success rate (McNemar's p = {pval(t['success']['p_value'])}). "
                            "Validate it on the holdout split first.")
        elif cheapest is not None and cheapest["arm_id"] == base["arm_id"]:
            recs.append(f"The baseline, {_arm_name(base)}, is the cheapest configuration per successful task.")
    for k, v in by_type.most_common(2):
        if k in TAXONOMY:
            recs.append(f"{label(k)} ({v} run{'s' if v != 1 else ''}): {TAXONOMY[k][2]}")
    # The optimization engine, on this experiment's runs and constraints.
    engine_rows = []
    if exp.data_source in ("live", "demo") and base:
        from ..optimizer import analyze

        arm0 = next(a for a in exp.arms if a.id == base["arm_id"])
        cons = {k: v for k, v in ((exp.config or {}).get("constraints") or {}).items() if v is not None}
        try:
            eng = analyze(db, exp.data_source, cons, "balanced", [exp.id],
                          {"agent_configuration_id": arm0.agent_configuration_id, "provider_key": arm0.provider_key,
                           "model_id": arm0.model_id}, save=False)
        except Exception:  # noqa: BLE001 - a report must still build if the engine can't run
            eng = {}
        for r in eng.get("recommendations", []):
            engine_rows.append([r["title"], r["recommended_configuration"],
                                "—" if r["expected_cost_reduction_pct"] is None else f"{r['expected_cost_reduction_pct']:+.1f}%",
                                r["expected_quality_impact"], r["sample_size"], r["uncertainty"], r["risks"],
                                r["validation_experiment"]])
        if eng.get("limiting_factors"):
            recs = [f"No configuration meets every constraint. {x}" for x in eng["limiting_factors"]] + recs
    s["recommendations"] = {
        "paragraphs": ["From the optimization engine, using only this experiment's measured runs and its business "
                       "constraints. Cost changes are measured on shared tasks; anything projected beyond them is "
                       "labeled as a prediction in the app. Failure-driven actions follow."],
        "bullets": recs or ["No recommendation: the experiment needs more graded runs."],
        "tables": [table("Engine recommendations", ["Recommendation", "Recommended configuration", "Cost change",
                                                     "Quality impact", "Shared tasks", "Uncertainty", "Risks", "Validation"],
                         engine_rows)] if engine_rows else [],
    }

    # ---- projected annual savings
    if fin:
        sc_rows = [[w.capitalize(), usd(fin["scenarios"][w]["annual_savings"]), usd(fin["scenarios"][w]["monthly_savings"]),
                    "not defined" if fin["scenarios"][w]["roi_pct"] is None else f"{fin['scenarios'][w]['roi_pct']:,.0f}%",
                    "never" if fin["scenarios"][w]["payback_months"] is None else f"{fin['scenarios'][w]['payback_months']:.1f} months",
                    fin["scenario_rules"][w]] for w in ("conservative", "base", "optimistic")]
        scale = [[num(x["volume"]), usd(x["monthly_savings"]), usd(x["annual_savings"]),
                  "not defined" if x["roi_pct"] is None else f"{x['roi_pct']:,.0f}%"] for x in fin["scale"]]
        s["annual_savings"] = {
            "paragraphs": ["Projections, not measurements. They combine measured unit costs with the assumptions in "
                           "the financial analysis."],
            "tables": [table("Scenarios", ["Scenario", "Annual savings", "Monthly savings", "ROI", "Payback", "Rule"], sc_rows),
                       table("Scale", ["Tasks per month", "Monthly savings", "Annual savings", "ROI"], scale)],
        }
    else:
        s["annual_savings"] = {"paragraphs": ["Not available without graded runs."]}

    # ---- risks
    risks = []
    if demo:
        risks.append("Simulated data: every figure in this report comes from demo runs.")
    small = [a for a in arms if a["insufficient_sample"]]
    if small:
        risks.append(f"{len(small)} configuration(s) have fewer than {MIN_PAIRED_TASKS} tasks; differences are "
                     "indicative only.")
    low = sum(a["low_confidence_runs"] for a in arms)
    if low:
        risks.append(f"{low} run(s) were graded by a local or self-judging model and left out of headline metrics.")
    if any(not a["cost_verified"] for a in arms):
        risks.append("Some costs use unverified prices (seeded at the provider's peak rate, so they err high). "
                     "Confirm prices in Settings.")
    if len(arms) > 2:
        risks.append(f"{len(arms) - 1} configurations were each tested against the baseline; p-values are not "
                     "adjusted for multiple comparisons, so one in twenty comparisons can look significant by chance.")
    risks += ["Benchmark tasks are a sample of work; production tasks may differ in difficulty and length.",
              "Repetitions of the same task are not independent, which the success test's pairing treats as separate "
              "attempts.",
              "Financial projections depend on the listed assumptions; the sensitivity table shows which matter most."]
    s["risks"] = {"bullets": risks}

    # ---- roadmap
    target = cand if cand else base
    s["roadmap"] = {
        "paragraphs": ["A suggested plan, built from this experiment's results. Adjust it to your rollout process."],
        "bullets": [
            f"Validate: run {_arm_name(target)} and the baseline on the holdout split with at least "
            f"{MIN_PAIRED_TASKS} tasks and 3 repetitions, and confirm the success-rate difference holds." if target
            else "Validate: run the experiment with graded results first.",
            "Pilot: route 10% of real volume to the chosen configuration for two weeks, tracking success rate, cost "
            "per successful task and P95 latency against the baseline's confidence intervals.",
            "Roll out: move the rest of the volume if the pilot stays inside those intervals; keep the baseline "
            "configuration available for rollback.",
            "Monitor: re-run this benchmark monthly and whenever a provider changes its model or prices.",
        ],
    }

    return {
        "title": inputs.get("title") or f"Executive report: {exp.name}",
        "generated_at": datetime.now(UTC).isoformat(),
        "experiment": {"id": exp.id, "name": exp.name, "data_source": exp.data_source, "status": exp.status},
        "candidate_arm_id": cand["arm_id"] if cand else None,
        "baseline_arm_id": base["arm_id"] if base else None,
        "simulated": demo,
        "data_source": exp.data_source,
        "sections": [{"key": k, "title": t, **s.get(k, {})} for k, t in SECTIONS],
        "chart": {"arms": [{"label": _arm_name(a), "success_rate": a["success_rate"], "ci": a["success_rate_ci"],
                            "cost_per_success": a["cost_per_success"], "quality": a["quality"]} for a in arms],
                  "monte_carlo": (fin or {}).get("monte_carlo", {}).get("monthly_savings")},
    }
