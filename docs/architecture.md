# Yardstick technical architecture

Yardstick runs benchmark tasks through AI models and agent teams, grades the results, and reports success, quality, cost, latency and failures with confidence intervals. It also models the financial case, recommends cheaper configurations and tests them, and imports run history from two other local tools, LoLo and 9to5.

This document covers how the pieces fit, how an experiment moves through the system, the security model, and the design for multi-user sign-in and access control, which is designed but not built. Related documents:

- [Entity relationship diagram](erd.md), generated from the models
- [API reference](api.md), generated from the OpenAPI schema
- [`PROGRESS.md`](../PROGRESS.md): decisions, assumptions, technical debt and the exit check of each phase

## System architecture

```mermaid
flowchart LR
    user([Browser])
    subgraph web["web: Next.js 16 (port 3000)"]
        pages["Pages and components<br/>shadcn/ui, ECharts, React Flow"]
    end
    subgraph api["api: FastAPI (port 8000)"]
        mw["Middleware<br/>CORS, security headers,<br/>body limit, rate limit"]
        routers["Routers<br/>experiments, playground, catalog,<br/>dashboard, analysis, finance,<br/>optimize, integrations, product"]
        worker["Job worker<br/>(asyncio loop)"]
        executor["Executor<br/>runs, budget checks,<br/>pause and cancel"]
        runner["Agent runner<br/>1, 2, 4, 8 agents or a custom graph"]
        evaluation["Evaluation<br/>graders, LLM judge, embeddings"]
        analysis["Statistics, failure analysis,<br/>finance, optimizer,<br/>autonomous loop, reports"]
        importers["Importers<br/>(read-only)"]
    end
    pg[(Postgres 17)]
    sandbox["Throwaway Docker container<br/>no network, 256 MB, 1 CPU"]
    providers["Model providers<br/>DeepSeek, Anthropic, OpenAI,<br/>Gemini, LM Studio"]
    lolo[/"LoLo and 9to5 folders<br/>(mounted read-only)"/]

    user --> pages
    pages -- "REST" --> mw
    pages -- "WebSocket: live run events" --> routers
    mw --> routers
    routers --> pg
    routers -- "enqueue job" --> pg
    worker -- "claim job (SKIP LOCKED)" --> pg
    worker --> executor --> runner --> providers
    executor --> evaluation
    evaluation -- "unit-test tasks" --> sandbox
    evaluation -- "judge, embeddings" --> providers
    executor --> pg
    routers --> analysis --> pg
    importers --> lolo
    importers --> pg
```

Three services, matching `docker-compose.yml`: Postgres, the API and the web app. There is no Redis or Celery. Background work lives in a `jobs` table that a single asyncio worker inside the API process claims with `SELECT ... FOR UPDATE SKIP LOCKED`. That keeps the deployment to three containers and makes recovery a database question: on startup the worker re-queues jobs that were running when the process stopped.

## Components

**Web app** (`web/`). Next.js 16 with the App Router, built as a standalone server. Every page is a client component that calls the API directly from the browser (`web/lib/api.ts`). The base URL is baked in at build time from `NEXT_PUBLIC_API_URL`. A data-source switch (Demo, Live, Imported) is part of the app state and is sent with every query, so the three kinds of data never mix in one view. The experiment page subscribes to a WebSocket for live agent events.

**API** (`api/app/`). FastAPI with SQLAlchemy 2 and Alembic.

| Module | Responsibility |
|---|---|
| `routers/` | HTTP endpoints, grouped by area. Input validation is in Pydantic models on each route. |
| `experiments/worker.py` | Claims jobs and runs their handlers: `run_experiment` and `autonomous_run`. |
| `experiments/executor.py` | Expands an experiment into runs (arm × task × repetition), runs them with bounded concurrency, records traces, cost and grades, and stops on pause, cancel or a budget cap. |
| `experiments/estimate.py`, `pricing.py` | Pre-run estimates of calls, tokens, cost and time; prices; the budget ledger; the per-experiment and monthly caps. |
| `agents/` | Agent architectures (1, 2, 4 and 8 agents, and custom graphs from the workflow editor), the runner that executes their stages, and routed configurations. |
| `providers/` | One adapter per API shape (OpenAI-compatible, Anthropic) behind a common interface. Errors are classified into the failure taxonomy at the source. |
| `evaluation/` | Deterministic graders (exact match, numeric, JSON schema, SQL result sets, required facts, unit tests in the sandbox), the LLM judge, and embedding similarity. |
| `analytics.py`, `stats.py` | Run metrics, bootstrap confidence intervals, paired permutation and McNemar tests. |
| `failures.py` | Rule-based classification of failed runs into the 15 failure types, with evidence. |
| `finance.py` | ROI, payback, TCO, scenarios, Monte Carlo and sensitivity. Every figure is labeled measured, estimated or projected. |
| `optimizer.py`, `autonomous.py` | Constraint checks, the Pareto frontier, recommendations, and the autonomous change-measure-accept loop with holdout validation and rollback. |
| `importers.py` | LoLo and 9to5 history, read-only. |
| `reports/` | Executive reports from fixed templates; PDF, Excel, CSV and JSON exports. |
| `product_analytics.py` | Product events and the metrics computed from them. |
| `security.py` | Secret redaction, security headers, the request body limit. |

## How an experiment runs

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant DB as Postgres
    participant W as Worker
    participant P as Provider
    B->>A: POST /api/experiments (draft)
    A->>DB: experiment, arms (with config snapshots)
    B->>A: POST /api/experiments/{id}/start
    A->>A: estimate cost and time, check caps
    alt over a cap
        A-->>B: 409 blocked, with reasons
    else above the confirmation threshold
        A-->>B: 409 needs confirmation
    else allowed
        A->>DB: claim draft atomically, insert job
        A-->>B: queued
    end
    W->>DB: claim job (FOR UPDATE SKIP LOCKED)
    loop each run, with bounded concurrency
        W->>DB: check status (paused or cancelled?) and spend against caps
        W->>P: agent calls, stage by stage
        P-->>W: output, tokens
        W->>DB: traces, ledger entry, grade
        W-->>B: events over the WebSocket
    end
    W->>DB: experiment completed, product event
```

Arms snapshot their agent configuration when the experiment is created, so editing a configuration later never changes what a past experiment ran. Runs are keyed by (experiment, arm, task, repetition) with a unique constraint, so a restart resumes the remaining runs and never repeats a finished one.

## Data model

Twenty-six tables; see the [ERD](erd.md). The main groups:

- **Tenancy (ready, not enforced):** `organizations`, `users`, `projects`. One of each is seeded for the local user.
- **Catalog:** `providers`, `models`, `model_pricing` (effective-dated, with source and a verified flag), `datasets`, `benchmark_tasks`, `agent_configurations` (versioned).
- **Execution:** `experiments`, `experiment_arms`, `experiment_runs`, `execution_traces`, `evaluation_results`, `jobs`, `budget_ledger`.
- **Analysis:** `failure_analyses`, `financial_scenarios`, `reports`, `optimization_recommendations`, `autonomous_runs`.
- **Operations:** `audit_logs`, `product_events`, `app_settings`, `playground_configs`, `playground_runs`.

Every run carries a `data_source` of `demo`, `live` or `imported`. Demo data is generated at first start and labeled everywhere. Imported runs also carry `source_system` and `cost_basis`; subscription-billed runs have no metered cost and are never shown as $0.

Column types stay portable (JSON, not JSONB) so the unit tests run on SQLite. Migrations are Alembic revisions in `api/alembic/versions/`, applied on API container start.

## Statistics

Comparisons use 95% bootstrap confidence intervals (2,000 resamples, percentile method) for success rate, quality, cost per success and P50 latency. For 0/1 outcomes the resample mean is drawn directly from its binomial distribution, which gives the same interval faster. Each configuration is tested against the baseline with a paired permutation test on per-task quality and McNemar's exact test on success. Fewer than 10 shared tasks is reported as an insufficient sample and never as significant. p-values aren't adjusted for multiple comparisons, and the UI says so.

## Security model

Yardstick runs as one local user. The table maps each item in the spec's security list to what implements it.

| Requirement | Implementation |
|---|---|
| Store API credentials securely | Keys come only from environment variables (`.env`, git-ignored). They're never stored in the database, returned by the API or logged. The API reports only whether a key is set. |
| Never expose credentials in frontend code | The browser never sees a key; all provider calls are server-side. The web build has only the API's URL. |
| Validate all user inputs | Pydantic models with bounds and patterns on every route. Pricing, budgets, experiment settings and imports are range-checked. |
| Validate uploaded datasets | 2 MB and 5,000-task limits, `.csv` or `.json` only, every row checked for required fields, a known grading method, its grading config and unique keys. Errors are reported per row and nothing is saved if any row fails. |
| Isolate generated code execution | Unit-test tasks run in a new `python:3.12-slim` container per run: no network, read-only root filesystem, 256 MB memory, 1 CPU, 64 processes, all capabilities dropped, `no-new-privileges`, user `nobody`. Code is passed as an argument, so nothing on the host is mounted. |
| Execution time and resource limits | The sandbox limits above plus a per-task timeout; per-call provider timeouts; per-task `max_time_s` and `max_cost_usd`. |
| Restrict network access for generated code | `network_disabled=True` on every sandbox container. |
| API rate limiting | 120 mutating requests a minute per client (in memory, per process). Read-only calculators and page-view events are exempt. |
| Execution cancellation | Pause and cancel on experiments and Stop on autonomous runs; the executor checks status before every run. |
| Recovery from interrupted experiments | Jobs and runs left running are re-queued on startup; finished runs are kept. |
| Prevent unintended duplicate execution | Starting a draft is an atomic `UPDATE ... WHERE status = 'draft'`, so a double click queues it once. Jobs are claimed with `SKIP LOCKED`. Runs are unique per (experiment, arm, task, repetition). Imports are de-duplicated by external ID. |
| Redact sensitive information from logs | A logging filter redacts configured keys, `sk-`/`AIza` style keys, bearer tokens, `api_key=`/`token=` values and database passwords from every record. Provider error text is redacted before it's stored. |
| Audit logging | `audit_logs` records experiment create, start, pause and cancel, dataset uploads, configuration saves, pricing and budget changes, custom provider URLs, imports, exports, AI explanations, regrades and autonomous runs. |
| Hard expenditure limits | Per-experiment and monthly caps, checked before start and before every run; spending stops when a cap is reached. A paid model with no price can't run. |
| Secure environment configuration | Typed settings from environment variables (`pydantic-settings`); `.env.example` documents every variable; Docker Compose works without a `.env`. |
| Response hardening | API: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a `default-src 'none'` CSP on JSON responses, a 5 MB request body limit, and CORS limited to the web app's origins, methods and `Content-Type`. Web: a Content Security Policy limiting scripts, styles and connections to the app and its API, plus the same headers. |
| Network exposure | Docker Compose publishes Postgres, the API and the web app on `127.0.0.1` only. |
| Least privilege in containers | The web container runs as the unprivileged `node` user. The API container runs as root because it drives the host's Docker socket for the sandbox, which already grants host-level control; this is acceptable for a single-user local tool and is the first thing the multi-user design below changes. |
| Dependency vulnerabilities | CI runs `pip-audit` on the locked Python dependencies and `npm audit` on the production web dependencies. |

## Multi-user auth and access-control design

Designed, not built. The spec keeps Yardstick single-user for now. This is how it becomes a shared, multi-tenant service without rewriting the data model.

### Identity

- **Sign-in** through an external OpenID Connect provider (Google Workspace, Microsoft Entra ID, Okta or Auth0), using the authorization-code flow with PKCE. Yardstick never stores passwords.
- **Sessions** for the browser: the API issues a short-lived session (15 minutes, sliding, 8 hours absolute) in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie. Sessions live in a `sessions` table so they can be revoked. Mutating requests also need a CSRF token, because the cookie is sent automatically.
- **API tokens** for scripts and CI: per-user personal access tokens and per-project service tokens, shown once, stored as SHA-256 hashes with a prefix for lookup, scoped to one organization and a set of permissions, with expiry and last-used time.
- **WebSocket** connections authenticate with the session cookie on the upgrade request and are closed when the session ends.
- On first sign-in a user is matched to an organization by verified email domain or an invitation. `users` gains `external_subject` (unique per issuer), `status` and `last_seen_at`.

### Tenancy

- Every tenant-owned row gets an `organization_id` (and `project_id` where it belongs to a project): datasets, agent configurations, experiments and everything under them, prices, settings, budgets, reports, scenarios, recommendations, autonomous runs, audit logs and product events. Built-in tasks and architectures stay global and read-only.
- **Enforcement in two layers.** In the application, every query goes through a repository that adds the tenant filter from the request's principal; no route builds unscoped queries. In the database, Postgres row-level security policies on every tenant table check `organization_id = current_setting('app.org_id')`, which the API sets per transaction. A missed filter returns no rows instead of another tenant's data.
- Unique constraints that are global today (dataset names, configuration names) become unique per organization.

### Roles and permissions

Roles are granted per organization, with optional per-project overrides.

| Permission | Viewer | Analyst | Engineer | Admin | Owner |
|---|---|---|---|---|---|
| View dashboards, traces, reports | ✓ | ✓ | ✓ | ✓ | ✓ |
| Export reports, use the ROI calculator | | ✓ | ✓ | ✓ | ✓ |
| Create experiments, datasets, agent configurations | | | ✓ | ✓ | ✓ |
| Start paid runs (up to the user's spend limit) | | | ✓ | ✓ | ✓ |
| Run autonomous optimization, validate recommendations | | | ✓ | ✓ | ✓ |
| Import LoLo or 9to5 history | | | | ✓ | ✓ |
| Manage provider keys, prices and budget caps | | | | ✓ | ✓ |
| Manage members and roles, view the audit log | | | | ✓ | ✓ |
| Billing, delete the organization | | | | | ✓ |

Permissions are checked by a dependency on each route (`require("experiments:start")`), declared next to the route so the API reference can list them. Paid actions also check a per-user monthly spend limit in addition to the organization's caps; the budget ledger gains a `user_id`.

### Secrets per tenant

Each organization brings its own provider keys. Keys are stored encrypted with envelope encryption: a per-organization data key encrypted by a key in a cloud KMS (or a local master key for self-hosting), decrypted only in the worker at call time, never returned by the API (the UI shows the last four characters), and rotated without downtime by keeping key versions.

### Isolation of generated code

Mounting the host's Docker socket into the API is acceptable for one local user, not for tenants. In the multi-user design the sandbox moves to a separate service that runs each container under gVisor (or in Firecracker microVMs), with a per-tenant concurrency quota, and the API talks to it over an authenticated internal API. The API container then runs as a non-root user without the socket.

### Audit, analytics and limits

- `audit_logs` gains `actor_user_id`, `organization_id`, `ip` and `user_agent`, and records sign-ins, failed sign-ins, role changes, key changes and token use. It is append-only for the application's database role.
- `product_events.actor` becomes the user ID, which turns the existing adoption metrics (active users, activation, retention) into per-user and per-organization numbers with no other change.
- Rate limits move from in-memory per process to Postgres (or Redis, if added), keyed by user and by organization.

### Migration from single-user

1. Add the columns as nullable and backfill every row with the seeded "Local workspace" organization and "Default project".
2. Make the columns `NOT NULL`, add the per-organization unique constraints and enable row-level security.
3. Ship sign-in behind a setting. With it off, requests run as the seeded local user, so self-hosted single-user installs keep working.

## Product analytics

User actions and their measured outcomes are recorded server-side in `product_events` (the web app sends only page views). Demo seeding and imports write no events. The Settings page computes the spec's metrics from these events: the north star (live tasks that succeeded, met the experiment's quality threshold and stayed within the task's cost budget), activation, daily, weekly and monthly active users, week-1 retention, time to the first successful experiment, experiments per active user, feature adoption, and business value from validated recommendations and kept autonomous changes (cost per success, quality, failure rate and latency changes). Human review effort and customer satisfaction aren't collected, and the panel says so.

## Performance

- The dashboard computes metrics in Python from one query that selects only the columns it needs. On the demo data (about 1,300 runs) it answers in under 200 ms on Postgres; on about 6,300 runs the performance tests hold it to a 3-second budget on a CI runner, and it takes about 300 ms locally.
- Bootstrap intervals are computed only where a view shows them.
- The browser reaches the API at `127.0.0.1`. On Windows `localhost` resolves to IPv6 first, and each new connection to the IPv4-only API waited about 210 ms before falling back.
- `pytest -m perf` and `web/e2e/perf.spec.ts` guard these numbers in CI.

## Configuration, logging and deployment

- Settings are typed (`api/app/config.py`) and read from the environment or `.env`; see `.env.example`.
- Logs are one JSON object per line on stdout, with secrets redacted.
- `docker compose up --build` builds the API and web images, starts Postgres with a health check, applies migrations and seeds the base and demo data. The importers read LoLo and 9to5 from read-only mounts set by `LOLO_DIR` and `NINETOFIVE_DIR`.

## Testing and CI

- **Unit and integration:** `pytest` on SQLite with a scripted provider: graders, the sandbox (when Docker is available), the runner, experiments end to end, statistics, failure analysis, finance, the optimizer, the autonomous loop, importers, security, product analytics and generated docs.
- **Performance:** `pytest -m perf` and the page-load browser test.
- **End to end:** Playwright against the running stack. The demo and page-load specs need no keys and run in CI. The workflow, Phase 2 and Phase 3 specs make paid model calls and are run by hand.
- **CI** (`.github/workflows/ci.yml`): backend tests, the migration chain on Postgres, perf tests, generated-docs check and `pip-audit` on Ubuntu; lint, typecheck, build and `npm audit` for the web app; `docker compose up --build` from the checkout plus the browser tests; backend tests and the web build on Windows.
