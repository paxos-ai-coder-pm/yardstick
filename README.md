# Yardstick

[![CI](https://github.com/paxos-ai-coder-pm/yardstick/actions/workflows/ci.yml/badge.svg)](https://github.com/paxos-ai-coder-pm/yardstick/actions/workflows/ci.yml)

Yardstick measures what AI models and agent teams actually deliver: how often they succeed, what each success costs, how long it takes and where it breaks. You run the same benchmark tasks through different configurations, such as one agent against an eight-agent team, and compare them with confidence intervals and a cost estimate shown before anything runs.

It answers five questions:

1. Which model gives the best results for a given kind of task?
2. Does an eight-agent architecture beat a single agent?
3. What does each successfully completed task cost?
4. Where, when and why do agents fail?
5. Can spend go down without losing quality?

## Quick start

This gets you to the dashboard on demo data. It needs no API keys and spends nothing.

You need **Git** and **Docker**:

- **Windows:** [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/). Start it and wait until it says "Engine running" before you continue.
- **Linux:** [Docker Engine](https://docs.docker.com/engine/install/) with the Compose plugin (`docker compose version` should print a version). If `docker` commands fail with "permission denied", either put `sudo` in front of them or add yourself to the `docker` group (`sudo usermod -aG docker $USER`, then log out and back in).

Then, in PowerShell on Windows or a terminal on Linux:

```bash
git clone https://github.com/paxos-ai-coder-pm/yardstick.git
cd yardstick
docker compose up --build
```

The first build downloads and builds everything and takes a few minutes. It's ready when the log shows `Application startup complete` from the API and `Ready` from the web app.

Open **http://localhost:3000**. The dashboard shows 11 simulated experiments, labeled "Simulated" everywhere. Every page works on this data.

To stop, press `Ctrl+C` in that terminal. `docker compose up` starts it again (without `--build` it starts in seconds). `docker compose down -v` removes it and its database.

### If something goes wrong

- **"port is already allocated"** (5432, 8000 or 3000): another program is using that port. Stop it, or stop a Postgres you already run, and try again.
- **"Cannot connect to the Docker daemon"** or **"open //./pipe/dockerDesktopLinuxEngine"**: Docker isn't running. Start Docker Desktop (Windows) or `sudo systemctl start docker` (Linux).
- **The page says it can't reach the Yardstick API:** the API is still starting or has stopped. Check the terminal for errors from the `api` service.

## Live runs

Live experiments call real models and are paid, except on LM Studio. To enable them, copy the settings template and add a key:

```bash
cp .env.example .env       # PowerShell: Copy-Item .env.example .env
```

Put your key after `DEEPSEEK_API_KEY=` in `.env`, then restart with `docker compose up`.

| Provider | Used for | Needs |
|---|---|---|
| DeepSeek | Default for live runs. `deepseek-flash` is tested, `deepseek-v4-pro` judges. | `DEEPSEEK_API_KEY` |
| Anthropic | Live runs when there's no DeepSeek key | `ANTHROPIC_API_KEY` and a price entered in Settings |
| LM Studio | Free local fallback, and local embeddings | LM Studio's server on port 1234 |
| OpenAI, Gemini, any OpenAI-compatible endpoint | Available in the builder and playground | Their key, or a URL in Settings |

DeepSeek's prices are seeded at their peak rate from DeepSeek's pricing page (read 2026-12-12) and marked unverified, so estimates err high. Confirm them in Settings.

Spending is capped at $2 per experiment and $20 per month, and anything estimated above $0.50 asks you first. Change the caps in Settings.

To import LoLo or 9to5 history, set `LOLO_DIR` and `NINETOFIVE_DIR` in `.env` to their folders. Docker mounts them read-only.

## What it does

**Measure**

- **Experiment builder.** Pick tasks, configurations (agent architecture plus model), repetitions, business constraints and metrics. Before you start, it estimates model calls, tokens, cost and time, and checks them against your budget caps.
- **Agent architectures.** One, two, four and eight agents, or your own graph from the drag-and-drop workflow editor. The eight-agent team copies 9to5: a manager, an architect, two builders working in parallel, three checkers working in parallel, and a reviewer who writes the final answer.
- **Live execution graph.** Watch each agent move through planning, executing, reviewing and done, with tokens, latency and cost per agent.
- **Benchmark.** 30 original tasks across 12 categories (also in [`datasets/`](datasets/)). 25 are graded by code: exact match, numeric tolerance, JSON schema, SQL result sets, required facts, and unit tests run in a throwaway Docker container with no network. The other 5 use an LLM judge. 7 tasks are held out for validation. Upload your own as CSV or JSON.
- **Comparison and statistics.** Success rate, quality, cost per successful task, P50/P95 latency, tokens, failure and retry rates, with 95% bootstrap confidence intervals, a paired permutation test and McNemar's test against the baseline. Fewer than 10 shared tasks is reported as an insufficient sample, never as significant.

**Understand**

- **Failure analysis.** Every failed run gets one of 15 failure types, where it happened, the evidence, a probable cause and a corrective action. An optional AI explanation is stored and shown separately.
- **Traces and replay.** Every run's timeline, retries, and each agent's inputs and outputs. "Replay with changes" re-runs a task with a different architecture, model or settings.
- **Bottlenecks.** Per-agent shares of cost and time, the slowest stage and failure hotspots.

**Decide**

- **ROI calculator and financial simulator.** Operating cost, savings, ROI, payback, break-even and TCO from measured unit costs and editable assumptions, with scenarios, a Monte Carlo simulation and a sensitivity analysis. Every figure is labeled measured, estimated or projected.
- **Optimization engine.** Checks every measured configuration against your constraints using confidence intervals, draws the Pareto frontier, and writes recommendations with evidence, expected impact, uncertainty, risks and a validation experiment you can run with one click.
- **Autonomous experiments.** Give a goal, constraints and a baseline. The loop changes one thing at a time, keeps a change only when the 95% CI clears the target, validates on holdout tasks and rolls back automatically if the result doesn't hold.
- **Executive reports.** Thirteen sections built from stored results, exported as PDF, Excel, CSV or JSON.

**Operate**

- **Budget safety.** Per-experiment and monthly caps, confirmation above a threshold, a ledger of every paid call and a hard stop at the cap. A paid model with no price can't run, because missing prices never count as zero.
- **LoLo and 9to5 importers.** Read-only. Imported runs appear under the **Imported** data source with their own badges, and their subscription cost is never shown as $0.
- **Product analytics.** Usage events and the north-star, adoption and business-value metrics, in Settings.
- **Demo mode.** Simulated data is labeled everywhere and never mixes with live or imported results.

## Documentation

- [Technical architecture](docs/architecture.md): system diagram, components, how an experiment runs, the security model and the multi-user auth design
- [Entity relationship diagram](docs/erd.md)
- [API reference](docs/api.md), also served live at http://127.0.0.1:8000/docs
- [Sample datasets](datasets/) in the upload format
- [`PROGRESS.md`](PROGRESS.md): plans, decisions, assumptions, known limitations and the exit check of each phase

## Development setup

Run Postgres in Docker and the API and web app on your machine, with reload on save. You need Git, Docker, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 20 or newer. uv installs Python 3.12 for you.

The commands are the same on Windows (PowerShell) and Linux. From the repository folder:

```bash
docker compose up -d postgres

cd api
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000 --reload
```

In a second terminal, from the repository folder:

```bash
cd web
npm install
npm run dev
```

Open http://localhost:3000. The API reads `.env` from the repository folder if there is one.

## Tests

```bash
cd api
uv run pytest                 # unit and integration tests; the sandbox tests skip without Docker
uv run pytest -m perf -s      # response times on about 6,300 runs

cd web                        # these need the app running (docker compose up, or the dev servers)
npx playwright install chromium
npx playwright test e2e/demo.spec.ts e2e/perf.spec.ts   # demo data, no keys, free
npx playwright test e2e/workflow.spec.ts   # paid: runs a real experiment on the default provider
npx playwright test e2e/phase2.spec.ts     # paid: needs a finished live experiment; see PROGRESS.md
npx playwright test e2e/phase3.spec.ts     # paid: imports, steps 10-15 and an autonomous run (capped)
```

CI runs on every push: backend tests, migrations on Postgres, performance tests, dependency audits, lint, typecheck and build, the full Docker Compose stack with the free browser tests, and the backend tests and web build on Windows. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## How it fits together

```
web (Next.js 16, shadcn/ui, ECharts, React Flow)
  │  REST + WebSocket
  ▼
api (FastAPI)
  ├─ routers ─ experiments, playground, catalog, dashboard, analysis,
  │            finance, optimize, integrations, product analytics
  ├─ worker  ─ asyncio loop claiming rows from the jobs table
  │    └─ executor ─ runs × agent runner ─ provider adapters (DeepSeek, Anthropic, LM Studio, …)
  │                 └─ evaluation ─ graders, Docker sandbox, embeddings, judge
  └─ Postgres ─ experiments, runs, traces, evaluations, prices, budget ledger, jobs, events
```

There is no Celery or Redis. Background work lives in a `jobs` table, and runs interrupted by a restart resume where they stopped. Details are in the [architecture document](docs/architecture.md).

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Functional MVP | Done |
| 2 | Failure analysis, ROI calculator, statistics, custom workflows, reports | Done |
| 3 | Optimization engine, autonomous experiments, 9to5 and LoLo importers | Done |
| 4 | CI, full test suite, performance, security, product analytics, docs | In progress |

Each phase's exit check is in [`PROGRESS.md`](PROGRESS.md). Yardstick runs as one local user; multi-user sign-in is designed in the architecture document but not built.
