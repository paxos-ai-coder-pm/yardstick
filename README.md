# Yardstick

Yardstick measures what AI models and agent teams actually deliver: how often they succeed, what each success costs, how long it takes and where it breaks. You run the same benchmark tasks through different configurations, such as one agent against an eight-agent team, and compare them with confidence intervals and a cost estimate shown before anything runs.

It answers five questions:

1. Which model gives the best results for a given kind of task?
2. Does an eight-agent architecture beat a single agent?
3. What does each successfully completed task cost?
4. Where, when and why do agents fail?
5. Can spend go down without losing quality?

Phases 1 to 3 of 4 are done. See [Status](#status) for what works today.

## What's in Phase 1

- **Experiment builder.** Pick tasks, configurations (agent architecture plus model), repetitions, business constraints and metrics. Before you start, it estimates model calls, tokens, cost and time, and checks them against your budget caps.
- **Agent architectures.** One, two, four and eight agents. The eight-agent team copies [9to5](../vikrants-dev-studio): a manager, an architect, two builders working in parallel, three checkers working in parallel, and a reviewer who writes the final answer.
- **Live execution graph.** Watch each agent move through planning, executing, reviewing and done, with tokens, latency and cost per agent, over a WebSocket.
- **Benchmark.** 30 original tasks across 12 categories. 25 are graded by code: exact match, numeric tolerance, JSON schema, SQL result sets, required facts, and unit tests run in a throwaway Docker container with no network. The other 5 use an LLM judge. 7 tasks are held out for validation.
- **Comparison.** Success rate, quality, cost per successful task, P50/P95 latency, tokens, failure and retry rates per configuration, with 95% bootstrap confidence intervals, deltas against the baseline, constraint checks and a warning when there are fewer than 10 tasks per arm.
- **Budget safety.** Caps per experiment ($2) and per month ($20), confirmation above $0.50, a ledger of every paid call, and a hard stop when a cap is reached. A paid model with no price can't run, because missing prices never count as zero.
- **Demo mode.** 11 simulated experiments so every screen works without keys. Simulated data is labeled everywhere and never mixes with live results.
- **Dashboard, playground, cost and evaluation views, settings.**

## What Phase 2 added

- **Failure analysis.** Every failed run gets one of the spec's 15 failure types, where it happened (agent and stage), the evidence it was classified from, a probable cause and a corrective action. Observed facts, the rule-based cause and an optional AI explanation are shown and stored separately. Agent communication failures are detected by grading each intermediate agent's output.
- **Execution traces and replay.** A searchable list of every run, and a run page with a timeline, retry history, each agent's inputs and outputs, and playback on the agent graph. "Replay with changes" re-runs the task with a different architecture, model or inference settings as a new one-task experiment.
- **Statistics.** Bootstrap 95% CIs on success, quality, cost per success and P50 latency. Each configuration is tested against the baseline with a paired permutation test (quality) and McNemar's exact test (success). Fewer than 10 shared tasks is reported as an insufficient sample, never as significant.
- **ROI calculator and financial simulator.** Measured unit costs and editable assumptions give operating cost, savings, ROI, payback, break-even volume and TCO, compared with another configuration or with the manual process. It includes conservative, base and optimistic scenarios, four volume levels, a Monte Carlo simulation and a sensitivity analysis. Every figure is labeled measured, estimated or projected.
- **Custom agent workflows.** A drag-and-drop editor in Agent Studio for agents and their connections. Parallel and sequential stages follow from the graph. Agents can be conditional and have their own prompt, model, retry limit and budget. Each save is a new version.
- **Executive reports.** Thirteen sections built from stored results by fixed templates, exported as PDF, Excel, CSV and JSON, plus an Executive Summary page.

## What Phase 3 added

- **Optimization engine.** Set business constraints (minimum quality and success, maximum cost per success, P95 latency and execution time, a monthly spend limit, preferred providers, local-only) and an objective. Every measured configuration is checked against each constraint using confidence intervals, and the engine draws the Pareto frontier. It writes recommendations with the current and recommended configuration, measured evidence, expected cost, quality and latency impact, sample size, uncertainty, risks and a validation experiment. Projections are kept apart from evidence. If nothing meets the constraints, it says which constraints are limiting.
- **Dynamic model routing.** A routed configuration sends each task to a configuration by difficulty. It runs and estimates like any other configuration, so a routing recommendation can be validated.
- **Autonomous experiments.** Give a goal, constraints, a baseline and what to try. The loop measures the baseline and finds bottlenecks. It then changes one thing at a time and keeps a change only when the 95% CI clears the target. It stops on the goal, a hard spend limit, an iteration or time cap, no improvement, or your Stop. Finally it validates on holdout tasks and rolls back automatically if the result doesn't hold. Every accepted configuration is a version you can roll back to.
- **Bottlenecks.** Per-agent shares of cost and time, the slowest stage and failure hotspots for any experiment.
- **LoLo and 9to5 importers.** Read-only, from Integrations. Imported runs appear under the **Imported** data source with LoLo or 9to5 badges. Their cost shows as "subscription (not metered)", never $0.

## Providers

| Provider | Used for | Needs |
|---|---|---|
| DeepSeek | Default for live runs. `deepseek-flash` is tested, `deepseek-v4-pro` judges. | `DEEPSEEK_API_KEY` |
| Anthropic | Live runs when there's no DeepSeek key | `ANTHROPIC_API_KEY` and a price entered in Settings |
| LM Studio | Free local fallback, and local embeddings | LM Studio's server on port 1234 |
| OpenAI, Gemini, any OpenAI-compatible endpoint | Available in the builder and playground | Their key, or a URL in Settings |

DeepSeek's prices are seeded at their peak rate from DeepSeek's pricing page (read 2026-12-12) and marked unverified, so estimates err high. Confirm them in Settings.

## Run it with Docker

You need Docker Desktop.

```bash
cp .env.example .env        # then add DEEPSEEK_API_KEY if you have one
docker compose up --build
```

Open http://localhost:3000. The API is at http://localhost:8000 and its interactive docs are at http://localhost:8000/docs.

With no keys at all, the dashboard runs on demo data and live experiments need LM Studio.

Docker mounts `../loop_agent` and `../vikrants-dev-studio` read-only for the importers. Set `LOLO_DIR` or `NINETOFIVE_DIR` if they live elsewhere.

## Run it for development

### Windows (PowerShell or Git Bash)

```bash
docker compose up -d postgres

cd api
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000 --reload

# in a second terminal
cd web
npm install
npm run dev
```

### Linux

The same commands work. If the code sandbox can't reach Docker, add your user to the `docker` group.

You need Python 3.12 (`uv python install 3.12`), Node 20 or newer, and Docker for Postgres and the code sandbox.

## Tests

```bash
cd api && uv run pytest              # 90 tests; the sandbox tests skip if Docker isn't running
cd web && npx playwright test e2e/demo.spec.ts   # needs the API and web app running
cd web && npx playwright test e2e/workflow.spec.ts   # runs a real experiment on the default provider
cd web && npx playwright test e2e/phase2.spec.ts     # needs a finished live experiment; see PROGRESS.md
cd web && npx playwright test e2e/phase3.spec.ts     # imports, steps 10-15 and an autonomous run (paid, capped)
```

## How it fits together

```
web (Next.js 16, shadcn/ui, ECharts, React Flow)
  │  REST + WebSocket
  ▼
api (FastAPI)
  ├─ routers ─ experiments, playground, catalog, dashboard, settings,
  │            analysis (traces, failures, replay), finance (ROI, reports)
  ├─ worker  ─ asyncio loop claiming rows from the jobs table
  │    └─ executor ─ runs × agent runner ─ provider adapters (DeepSeek, Anthropic, LM Studio, …)
  │                 └─ evaluation ─ graders, Docker sandbox, embeddings, judge
  └─ Postgres ─ experiments, runs, traces, evaluations, prices, budget ledger, jobs
```

There is no Celery or Redis. Background work lives in a `jobs` table, and runs interrupted by a restart resume where they stopped.

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Functional MVP | Done. See `PROGRESS.md` for the exit check. |
| 2 | Failure analysis, ROI calculator, statistics, custom workflows, reports | Done. See `PROGRESS.md` for the exit check. |
| 3 | Optimization engine, autonomous experiments, 9to5 and LoLo importers | Done. See `PROGRESS.md` for the exit check. |
| 4 | CI, full test suite, hardening, docs | Not started |

Navigation items for later phases open a page that says what's coming, rather than a dead link.
