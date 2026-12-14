# Yardstick progress

Spec: `AI-projects/agents-review/yardstick-spec.xml`. Current phase: **Phase 4 complete (2026-12-14).** All four phases are done. Next, per the spec: the docs session (product, business and portfolio deliverables), only when asked.

## Phase 4 plan

Exit criteria (spec): CI passes on a clean clone. A new user can follow the README on Windows or Linux and reach the dashboard in demo mode without help. The kickoff asks for both Windows and Linux.

Start check: 90 backend tests pass, typecheck clean, lint 0 errors, and the demo browser test passes against the running app (3/3). Nothing had broken since Phase 3.

| # | Task | Depends on | Acceptance |
|---|---|---|---|
| 1 | **Clean-clone setup.** `docker compose up` works without a `.env` file and without the LoLo and 9to5 folders next to the clone. The importer mounts default to empty folders inside the repo, and the importers report "nothing found" instead of failing. README links don't point outside the repo. | - | A fresh clone with no `.env` and no sibling folders starts and shows the demo dashboard. |
| 2 | **Security hardening.** Go through the spec's security list. Add: redaction of keys and tokens from logs and stored error text, security headers on the API and web app, ports bound to localhost only, the web container running as a non-root user, an upper limit on request body size, and dependency audits (`pip-audit`, `npm audit`) in CI. | - | Tests cover redaction, headers and the body limit. Audits report no high or critical issues, or each one is recorded with a reason. |
| 3 | **Product analytics.** A `product_events` table, events emitted for user actions (not demo seeding), and an endpoint and Settings panel computing the spec's north star, adoption and business-value metrics from those events. Metrics with no instrumented source (customer satisfaction, human review effort) say so. No values go into any document. | - | Tests check that actions emit events, demo seeding emits none, and each metric is computed from events. |
| 4 | **Performance.** Performance tests (`pytest -m perf`) on a seeded database of thousands of runs with time limits on the dashboard, comparison, traces and failures endpoints, plus a browser page-load check. Profile and fix whatever misses its limit. | - | Perf tests pass locally and in CI. Before and after timings are recorded here. |
| 5 | **Engineering deliverables.** `docs/architecture.md` (components, data flow, security model and the multi-user auth and access-control design), a system architecture diagram and an entity relationship diagram (Mermaid, the ERD generated from the models by a script), API documentation generated from the OpenAPI schema, and the benchmark datasets as files in `datasets/`. | - | Every item on the spec's engineering deliverables list exists and is linked from the README. |
| 6 | **CI on GitHub Actions.** Backend tests (including the Docker sandbox tests), migrations applied to a real Postgres, perf tests and `pip-audit` on Ubuntu; lint, typecheck, build and `npm audit` for the web app; `docker compose up --build` from the checkout plus the demo and page-load browser tests; backend tests and web build on Windows. Paid browser tests stay out of CI. | 1-5 | All jobs green on GitHub. |
| 7 | **README test from a clean clone.** Clone from GitHub into a new folder and follow the README word for word on Windows, then in Linux (WSL Ubuntu), fixing every step that doesn't work. | 6 | Both reach the demo dashboard, checked with the demo browser test against each. |

## Phase 4 exit check (2026-12-14)

Exit criteria: CI passes on a clean clone, and a new user can follow the README on Windows and on Linux and reach the dashboard in demo mode without help.

| Criterion | How it was checked | Result |
|---|---|---|
| CI passes on a clean clone | GitHub Actions run [49187375641](https://github.com/paxos-ai-coder-pm/yardstick/actions/runs/49187375641) on a fresh checkout of `main`. All four jobs passed: **Backend** (105 tests including the Docker sandbox, perf tests on about 6,300 runs, migrations applied to Postgres 17 with `alembic check` finding no drift, generated docs current, `pip-audit` clean), **Web** (lint 0 errors, typecheck, production build, `npm audit` clean), **Docker Compose and browser tests** (`cp .env.example .env`, `docker compose up --build`, then the demo and page-load browser tests, the CSP check on 18 pages and a header check), **Windows** (backend tests and web build on `windows-latest`). | Pass |
| README on Windows, demo mode | A new clone from GitHub into an empty folder, then the Quick start word for word in Git Bash on Windows 11 with Docker Desktop: `git clone ...`, `cd yardstick`, `docker compose up --build`. The log showed `Application startup complete` and `Ready` as the README says. At http://localhost:3000 the dashboard showed the 11 simulated experiments. The demo and page-load browser tests passed against it (4/4), with no CSP violations or console errors on 18 pages, and the API log had no errors. | Pass |
| README on Linux, demo mode | The same steps in WSL 2 Ubuntu (Linux 6.6) with a new clone from GitHub into an empty home folder. From inside Linux, `curl` got 200 from the API and the web app and demo data from the dashboard endpoint. The browser tests passed against it (4/4), with no CSP violations or console errors. The Docker job in CI repeats this on Ubuntu on every push. | Pass |

Both README tests set `COMPOSE_PROJECT_NAME` so they couldn't reuse the existing local `yardstick` project and its database volume. That was the only addition; every typed command came from the README. Both test stacks were removed afterwards and the original Postgres restarted.

### Phase 4 results

- **Security:** keys, tokens and database passwords are redacted from logs and stored errors. The API and web app send security headers and a CSP, and the API caps request bodies at 5 MB and limits CORS to the web app. Docker publishes ports on `127.0.0.1` only, and the web container runs as a non-root user. A double click can't start an experiment twice. Both dependency audits are clean. The architecture document maps every item in the spec's security list to its implementation.
- **Performance:** the browser reaches the API at `127.0.0.1`. On Windows, `localhost` cost about 210 ms per new connection, and the dashboard page went from about 1,340 ms to about 890 ms (including Playwright's 500 ms idle wait). The dashboard API went from 399 to about 190 ms on 1,267 demo runs, and the summary from 239 to about 150 ms. On about 6,300 runs locally: dashboard about 300 ms, failures about 560 ms, summary about 260 ms, everything else under 100 ms.
- **Product analytics:** 15 events and the spec's metrics, shown in Settings. The local database's `product_events` table was emptied after testing: its 120 rows were page views and actions from automated tests, not real usage.
- **Docs:** `docs/architecture.md` (with the multi-user auth and access-control design), `docs/erd.md`, `docs/api.md`, `docs/openapi.json` and `datasets/`, linked from the README.
- **Spend:** none. Phase 4 made no paid model calls.

### Bugs found and fixed during Phase 4

- **The first test in a run failed when its file didn't import the models.** `conftest.py` now registers every table before creating them.
- **The failures endpoint crashed on SQLite** when it sorted naive and timezone-aware dates together. The perf test found it.
- **The new log redaction broke uvicorn's access log**, which unpacks the record's arguments. Found by running the README's Docker steps from a local clone before pushing. Arguments now keep their shape, and a test checks this.
- **A fresh checkout failed the typecheck,** because Next's `PageProps` and `LayoutProps` types are generated into `.next/`. `npm run typecheck` now runs `next typegen` first. Found by the first CI run.
- **The sandbox crashed instead of reporting "unavailable"** when Docker couldn't run Linux containers or pull the image (Windows-container mode, as on GitHub's Windows runners). Found by the first CI run.

## Phase 3 plan

Exit criteria (spec): all 15 steps of the success workflow pass in the running app; imported LoLo and 9to5 runs appear in the dashboards with their source labels; automated tests pass. From the kickoff: the importers are read-only, 9to5 costs are "subscription (not metered)" and never $0, and the optimizer accepts a change only when the 95% confidence interval clears the target.

Start check: Phase 2 backend tests pass (83).

Source formats, read before writing the importers (nothing in either folder is changed):
- **LoLo** (`loop_agent/projects/<name>/`): `experiments.jsonl` has one line per experiment (id, timestamp, hypothesis, files_changed, metric, best_so_far, decision kept/discarded, duration_seconds of the evaluation, tests_passed/total, commit, notes). `metric.json` names the metric and its direction. `runner_state.json` lists every Claude Code session (label exp_NNN, seconds, exit code, reported list-price cost, turns); several sessions with one label are retries. `sessions/<label>.jsonl` is the stream-json log, whose `result` line has token usage and the model.
- **9to5** (`vikrants-dev-studio/.claude/team/`): `history.json` lists finished jobs (id, project, task, status finished/failed, start and end, attempts, active and build time, task count, summary, error). `runs/<id>.jsonl` is the stream-json log. The `subagent_type` on assistant messages and task notifications gives per-agent tokens, models, timing and outcome (architect, dev-1, dev-2, tester-*, reviewer, plus the lead). The `result` lines report cumulative usage and a list-price cost. Both projects run on the user's Claude subscription.

1. **Importers.** Read-only parsers for both formats. Each LoLo project and the 9to5 job history become an experiment with `data_source = "imported"` and a source label (LoLo or 9to5). Each LoLo experiment and each 9to5 job becomes a run with per-agent traces. Cost is never a number: `cost_basis = "subscription"`, shown as "subscription (not metered)". The list-price figure Claude Code reports is kept separately as information only. Re-importing is idempotent. A test proves the importers never write to the source folders. Docker mounts both folders read-only.
2. **Imported data in the dashboards.** The data-source toggle gains "Imported"; dashboards, traces and failure analysis show imported runs with LoLo or 9to5 badges, never mixed with live or demo data.
3. **Optimization engine.** Business constraints (minimum quality and success, maximum cost per success, P95 latency and execution time, monthly spend at a volume, preferred providers, local-only) and objectives. Every measured configuration is checked against every constraint, using confidence intervals as well as point estimates. Also: the Pareto frontier, constrained selection, and evidence-based recommendations with all ten required fields. Strategies only fire with measured evidence: cheaper model, fewer agents, routing by task difficulty, retry policy, token limits, and conditional human review. When nothing satisfies the constraints, the limiting factors are explained. Evidence and predictions are kept separate.
4. **Dynamic model routing.** A routed configuration sends each task to a configuration by difficulty or category. The executor and the estimate support it, so a routing recommendation can be validated in a normal experiment.
5. **Autonomous optimization loop.** Baseline, bottleneck analysis, hypothesis, a versioned modification, a controlled experiment on the same tasks, and evaluation against the current accepted configuration. A change is accepted only if the 95% CI of the target metric's change clears the target and no mandatory constraint is broken. Stopping conditions: objective reached, spend cap, iteration cap, time cap, no improvement, or a manual stop. Then holdout validation of the final configuration, with automatic rollback if it fails there, plus manual rollback to any accepted version. It runs as a background job with a hard spend limit.
6. **Bottlenecks.** Per-agent cost and latency share, the slowest stage, and failure hotspots for an experiment.
7. **Pages.** Optimization Engine, Autonomous Experiments and Integrations replace their placeholders. The report's recommendations section uses the engine.
8. **Exit check.** Import the real LoLo and 9to5 data. Run all 15 workflow steps in the browser on live DeepSeek data, including an autonomous run with holdout validation, and ask first if anything is estimated above $0.50.

## Phase 2 plan

Exit criteria (spec): on data from real live runs, a user can open a failed execution and see its full trace and classification; the ROI calculator produces results with every assumption shown; configuration comparisons show confidence intervals and test results; a report exports in every listed format (PDF, CSV, JSON, Excel). Automated tests pass.

Start check: Phase 1 backend tests pass (59).

1. **Failure classification.** One taxonomy module with the spec's 15 types. Rules classify each failed run from observable evidence only (provider errors, grader output, per-agent traces, judge dimension scores) and record where (agent and stage), the evidence, a rule-based probable cause and a corrective action. Agent communication failure is detected directly: an intermediate agent's output passes the grader but the final answer doesn't. An optional AI explanation (DeepSeek, cost recorded in the ledger) is stored and labeled separately from the observed facts. Old type names are migrated.
2. **Traces and replay.** Record per-step start offsets, retry history, cached and reasoning tokens. A searchable trace list across experiments, and a run page with a timeline, the agent graph, inputs and outputs, retry history, evaluation and classification. Replay has two parts: playback of the recorded trace on the graph, and re-running a failed task with a changed configuration (model, architecture, inference settings) as a new one-task experiment that goes through the normal estimate and budget rules.
3. **Statistics.** Exactly the spec's methods: bootstrap 95% CIs on every headline metric (adding cost per success and P50 latency), a paired permutation test on quality and McNemar's exact test on success, each arm against the baseline on shared tasks. Fewer than 10 paired tasks: "insufficient sample", never "significant". The method is named next to every result.
4. **Financial model, simulator and ROI calculator.** Measured inputs from a live experiment (tokens, success rate, API cost, judge cost) plus editable assumptions (volume, labor, review, failure handling, hardware, electricity, GPU utilization, infrastructure, investment). Outputs: monthly and annual opex, savings, break-even volume, payback, ROI, TCO; conservative, base and optimistic scenarios; the four scale points; Monte Carlo and sensitivity (tornado). Every number is labeled measured, estimated or projected; zero denominators return "not defined" with the reason; cost components that are subsets (retries, failed runs, agent communication) are shown as "of which" so nothing is counted twice.
5. **Custom agent workflows.** A drag-and-drop editor in Agent Studio (React Flow): agents, models, dependencies as edges, parallel and sequential stages derived from the graph, conditional execution, and per-agent prompt, retry limit and budget. The runner gains conditions, per-agent retries and per-agent budgets. Saved as versioned custom configurations usable in experiments.
6. **Executive reports.** The spec's 13 sections, built from stored results with no invented numbers, exported as PDF (reportlab), Excel (openpyxl), CSV and JSON. Saved report history. The Executive Summary page shows the summary for a chosen experiment.
7. **Pages.** Execution Traces, Failure Analysis, ROI Calculator, Reports and Executive Summary replace their "coming in Phase 2" placeholders.
8. **Exit check.** A live DeepSeek experiment with at least 10 tasks per arm (asking first if estimated above $0.50), then every criterion checked in the browser and the tests updated.

## Environment (checked 2026-12-12)

- Windows 11, 16 logical CPUs, 31 GB RAM, no NVIDIA GPU.
- Docker 29.4.2 with Compose v5. Docker Desktop had to be started at session start.
- Node 24, npm 12. Python 3.14 system-wide; Python 3.12.13 through uv, matching the Docker image.
- LM Studio server on port 1234 with gemma-3-4b, gemma-4-e4b, gpt-oss-20b and the nomic embedding model.
- No `ANTHROPIC_API_KEY`. DeepSeek became the live default at the user's request; `DEEPSEEK_API_KEY` is set in `.env`.
- Memory is the main constraint. With LM Studio holding a model, Docker and a separate Supabase stack running, Claude Code's memory guard killed the dev servers once. The production web build (`node .next/standalone/server.js`) uses far less memory than `next dev`.

## Phase 3 exit check (2026-12-13)

Exit criteria: all 15 steps of the success workflow pass in the running app; imported LoLo and 9to5 runs appear in the dashboards with their source labels; automated tests pass.

| Criterion | How it was checked | Result |
|---|---|---|
| Steps 1-9 (launch to compare) | `e2e/workflow.spec.ts` in the browser, live on DeepSeek | Pass |
| Step 10, investigate failed executions | `e2e/phase3.spec.ts` and `phase2.spec.ts`: open a failed live run from Failure Analysis, with its classification and trace | Pass |
| Step 11, identify bottlenecks | `e2e/phase3.spec.ts`: the experiment's new Bottlenecks tab shows per-agent cost and time shares and findings | Pass |
| Step 12, evidence-based recommendations | `e2e/phase3.spec.ts`: the Optimization page, with "Checked solver" as the current configuration, recommends "Use fewer agents" with all ten required fields, measured evidence and a separate prediction | Pass |
| Step 13, validate an optimized configuration | `e2e/phase3.spec.ts`: "Validate on holdout" creates a draft experiment, which is started and finished in the browser; the recommendation then shows "validated" (cheaper on holdout, no significant loss of success). The autonomous run also validated on holdout (below). | Pass |
| Step 14, calculate savings | `e2e/phase3.spec.ts`: the ROI calculator on the validation experiment shows monthly and annual savings | Pass |
| Step 15, export an executive report | `e2e/phase3.spec.ts`: a report for the validation experiment, whose recommendations section now comes from the engine, downloads as PDF; `phase2.spec.ts` covers all four formats | Pass |
| Imported LoLo and 9to5 runs with source labels | `e2e/phase3.spec.ts`: import from the Integrations page; the dashboard's Imported view, the trace list (LoLo and 9to5 badges), and a 9to5 job's per-agent steps. Live and demo views don't show them. Folder fingerprints (path, size, mtime and SHA-256 of every file) were identical before and after every import. In Docker, the mounts reject writes. | Pass |
| Automated tests | `uv run pytest`: 90 passed. Browser: 11 tests across `workflow`, `demo`, `phase2` and `phase3` specs, all passing; `demo` and the import test also passed against a clean Docker stack. Typecheck and production build pass; lint has 0 errors. | Pass |

Also run: `docker compose up --build` on fresh volumes (a separate `yardstick-clean` project). Migrations, seeding, the failure backfill, both importers through the read-only mounts, the DeepSeek key and the web app all worked. The stack was then removed and the original Postgres restarted.

### What the live runs showed

- **Imports:** LoLo had 2 projects with 12 experiments (all kept) and 9to5 had 2 jobs (one finished, one stopped early in BUILD). They hold 14 runs and about 43.7 million tokens. Claude Code reported a list-price equivalent of $33.56, shown for information and never counted as spend.
- **Recommendation validated:** "Use fewer agents" (Checked solver to Single Agent). The engine's evidence was 23 shared dev tasks. The holdout validation on 7 tasks found it cheaper per success, with no significant loss of success; 7 tasks is flagged as indicative only.
- **Autonomous run #1:** baseline Checked solver on `deepseek-flash`, with a goal of cutting cost per success by 30% while keeping success at 90% or above and P95 latency at or under 60 s. Iteration 1 (switch to Single Agent) measured a 64.4% cut (95% CI 50.3% to 75.3%) on 23 dev tasks, cleared the target and was accepted. The objective was reached at 58.5% against the baseline (CI 44.3% to 70.2%). On the 7 holdout tasks the single agent solved 6 of 7 (85.7%), below the 90% floor, so the loop rolled back to the baseline automatically. It spent $0.145 against its $0.45 hard limit.
- **Spend:** Phase 3 DeepSeek spend was about $0.18: two validation experiments at about $0.02 each, the autonomous run at $0.145 and a regression run of steps 1-9. Month to date is $0.34 of the $20 cap. Each paid run was estimated below $0.50 before it ran. The autonomous run's worst-case estimate was higher, but its hard limit was $0.45.

### Bugs found and fixed during the check

- **The 9to5 per-agent token counts were inflated.** Claude Code streams one message as several events that repeat its usage. Messages are now counted once by ID, and per-agent input now matches the job total. The stream reports no final per-agent output counts, so agents show 0 output with a note, and only the run total is exact.
- **Postgres rejected `SELECT DISTINCT` over a JSON column** in the startup retries fix, which the SQLite tests can't catch. The fix now selects distinct IDs.
- **The importer path defaults crashed the API in Docker** (`/app/app` has no grandparent folder). The defaults are now safe, and Docker sets the paths to the read-only mounts.
- **Recommendation status was read before validation updated it**, so a validated recommendation briefly showed "validating".
- **SQLite returns timezone-naive datetimes**, which broke date comparisons in the importers under the tests.

## Phase 2 exit check (2026-12-13)

Live data: experiment 18, "Phase 2 exit check: single agent vs checked solver", on DeepSeek `deepseek-flash` with `deepseek-v4-pro` as judge. Two arms ran all 23 dev tasks, 46 runs in total: the built-in single agent as baseline, and "Checked solver", a custom four-agent workflow with a conditional fixer built for this check. It was estimated at $0.27 before it ran, so no confirmation was needed, and actually cost $0.083. Re-grading the judge tasks after the judge fix below cost $0.03, and one AI explanation $0.0005. Total Phase 2 DeepSeek spend was about $0.13 (month to date $0.16 of the $20 cap).

| Criterion | How it was checked | Result |
|---|---|---|
| Open a failed execution and see its full trace and classification | `e2e/phase2.spec.ts`: Failure Analysis filtered to experiment 18, open the failed run, check the classification (observed, rule-based and AI sections), timeline, replay playback, and agent steps with inputs and outputs. Also checked by eye on runs 1303 and 1314. | Pass |
| ROI calculator produces results with every assumption shown | `e2e/phase2.spec.ts` on live data: every assumption group, measured inputs, Monte Carlo and sensitivity are shown, and results change when volume changes. Scenario ordering and zero denominators are covered by API tests. | Pass |
| Comparisons show confidence intervals and test results | `e2e/phase2.spec.ts`: experiment 18's comparison shows bootstrap CIs (success, quality, cost per success, P50 latency) and the significance table with McNemar's exact test, the paired permutation test, p-values and verdicts. | Pass |
| A report exports in every listed format | `e2e/phase2.spec.ts` generates a report for experiment 18 in the browser and downloads PDF, Excel, CSV and JSON. The live report's PDF was rendered and read page by page. | Pass |
| Automated tests pass | `uv run pytest`: 83 passed. Browser: `phase2.spec.ts` 6 passed, `demo.spec.ts` 3 passed, the Phase 1 live `workflow.spec.ts` 1 passed. Typecheck and production build pass; lint has 0 errors. | Pass |

What experiment 18 showed: the single agent passed 22 of 23 tasks (95.7%, 95% CI 87-100%) at $0.0005 per success; Checked solver passed 23 of 23 (100%) at $0.0012 per success. McNemar's exact test (p = 1.0) and the paired permutation test find no significant difference: one task separates them. The one real failure, run 1303, is a wrong number, classified as incorrect reasoning.

### Bugs the live check found and fixed

- **The judge ran out of tokens on hidden reasoning.** `deepseek-v4-pro` returned empty replies within its 1,200-token limit, which failed two runs and counted against the model. The judge now gets 4,000 tokens and reports truncation clearly. A run whose grading breaks is marked `grading_failed` and left out of headline metrics, like runs graded by a low-confidence judge. A new "Grade again" action re-grades a stored answer without re-running the agents.
- **The judge marked correct answers down.** It sees only the text after `FINAL ANSWER:`, and then penalized answers for "omitting the FINAL ANSWER line". The judge prompt now says the marker was removed. After re-grading, run 1314's failure turned out to be this bug, not the model.
- **A skipped conditional agent counted as -1 retries.** Fixed in the runner; existing runs were corrected at startup.
- **Scenarios could come out in the wrong order** when the baseline failed more often than the candidate, because the "time to handle a failure" change favored the candidate in the conservative case. Scenarios now move only things that work against the candidate, and put the baseline's success rate at its favorable CI bound. A test checks the order.
- **Scenario costs were "not defined" for models without per-token prices** (the simulated demo models). Measured cost now scales with the token change when there is no per-token price.
- The executive summary called a more expensive alternative "the strongest alternative on cost", and custom workflows appeared as "Custom workflow" instead of by name.

## Phase 1 exit check

Exit criteria: steps 1 to 9 of the success workflow pass in the running app, in demo mode and in live mode on DeepSeek, and the automated tests pass.

| Check | Result |
|---|---|
| Backend tests (`uv run pytest`) | 59 passed, including Docker sandbox tests |
| Frontend typecheck, production build | Pass |
| Lint | 0 errors, 116 warnings (see technical debt) |
| Demo-mode browser tests (`e2e/demo.spec.ts`) | 3 passed: dashboard and filters, every nav page loads, demo comparison |
| Live steps 1-9 through the UI (`e2e/workflow.spec.ts`) on DeepSeek | Passed, twice in a row against local servers and once against Docker |
| Live run on LM Studio (through the API) | Passed: 1 vs 8 agents on gemma-3-4b, all 4 runs succeeded |
| `docker compose up --build` on fresh volumes | Passed: migrations, seeding, web, API, DeepSeek key, and the code sandbox through the Docker socket |

Total DeepSeek spend for all Phase 1 testing: about $0.03.

### What the exit check showed

On one task (MR-02), single agent vs the eight-agent 9to5 roster on `deepseek-flash`:

| Configuration | Result | Time | Tokens | Cost |
|---|---|---|---|---|
| Single agent | pass | 1.4 s | 383 | $0.0003 |
| Eight agents | pass | 17.6 s | 8,547 | $0.0081 |

One task is far too few to conclude anything (the UI flags it as an insufficient sample); it only proves the pipeline works end to end.

### Bugs the live check found and fixed

- `deepseek-flash` spends output tokens on hidden reasoning. With a 400-token limit the three checkers returned empty replies, reported as a misleading "dependency failure". Empty replies that hit the limit now report `incomplete_task` with the reasoning-token count, the failing agent's own failure type is kept, and hosted runs default to 2,000 tokens per call.
- A fast hosted run could finish before the experiment page connected, leaving the live view blank. The page now stays connected for live experiments and catches up from the server's snapshot.
- Form labels in the builder weren't tied to their inputs (an accessibility bug). They now wrap their controls.

## Completed

1. Repo, Docker Compose (postgres, api, web), `.env.example`, Dockerfiles.
2. Database models and the initial Alembic migration, applied on a clean Postgres.
3. Provider layer: DeepSeek, Anthropic, LM Studio, OpenAI, Gemini and custom endpoints through one OpenAI-compatible adapter plus an Anthropic adapter; model discovery; a mock for tests.
4. Agent architectures (1, 2, 4, 8 agents) and a stage runner with parallel stages, retries, a call limit and budget checks.
5. 30 benchmark tasks; every deterministic reference answer passes its grader.
6. Evaluation engine: deterministic graders, Docker sandbox (no network, CPU/memory/pid limits, read-only, non-root), embedding similarity, LLM judge with confidence labels.
7. Pricing with history, budget ledger, pre-run estimate, caps and confirmation.
8. Job-table worker, experiment executor, pause/resume/cancel/duplicate/archive, restart recovery.
9. WebSocket live events with a snapshot for late joiners.
10. Demo data: 11 labeled experiments and 3 sample recommendations.
11. Frontend: dashboard (spec layout plus extra analysis), playground, experiment builder, experiment detail with live graph, comparison and run inspector, agent studio, benchmarks with upload, live executions, evaluations, cost analytics, settings, and "coming in Phase N" pages.
12. Tests: pytest suite and Playwright specs.

## Pending

Nothing for Phase 4. Per the spec, the docs session (product management, business and portfolio deliverables) comes next and starts only when asked.

Future work noted by the spec (not built): starting LoLo or 9to5 runs from Yardstick. Importing is read-only and on demand.

## Architectural decisions

- No Celery or Redis. A Postgres `jobs` table with an asyncio worker inside the API process.
- Database types stay portable (JSON, not JSONB) so unit tests run on SQLite.
- Live provider order: DeepSeek, then Anthropic, then LM Studio. The judge is always a different model from the one under test where one is available (`deepseek-v4-pro` judges `deepseek-flash`).
- DeepSeek prices are seeded at the peak rate, marked unverified, with source and date. Off-peak is half, so estimates and recorded costs err high. Cached-input discounts are not applied yet.
- The eight-agent reviewer also writes the final answer, because a benchmark task needs one graded output. In 9to5 the reviewer only gives a verdict.
- Runs keep the final agent's full reply; each grader extracts the part it needs (text after `FINAL ANSWER:`, a code block, a SQL block or JSON).
- The code sandbox passes code to the container as a base64 argument, so nothing on the host is mounted. In Docker Compose the API reaches the host's Docker through the mounted socket, which gives the API container control of Docker; acceptable for a local single-user tool, documented here.
- Headline success and quality leave out runs graded by a local or self-judging model.
- Experiment arms store a snapshot of their agent configuration so later edits can't change past results.
- The UI uses native `<select>` elements rather than the Base UI select from shadcn's new style, to keep forms simple and reliable.

- Phase 2: failure classification is rule-based and uses recorded evidence only. The AI explanation is optional and paid. It is stored in its own field, labeled "AI-generated", and never mixed into the observed evidence or the rule-based cause.
- Phase 2: agent communication failure is detected directly, by running the task's deterministic grader on each intermediate agent's output. If one passes and the final answer doesn't, the answer was lost between agents.
- Phase 2: McNemar's test pairs attempts by task and repetition; the permutation test pairs per-task mean quality. p-values are not adjusted for multiple comparisons, and the UI and reports say so.
- Phase 2: hardware is a one-time investment and never also a monthly cost. Retries, failed runs and agent-to-agent messages are "of which" parts of the measured API cost, never added to it.
- Phase 2: reports are assembled by fixed templates from stored numbers, with no language model. The assembled content is stored, so every export matches the preview.
- Phase 2: replay creates a new one-task draft experiment, so it goes through the normal estimate, caps and confirmation.

- Phase 3: imported runs reuse the experiment and run tables with `data_source = "imported"` and a `source_system`. Dashboards, traces and failure analysis therefore work on them unchanged, and the data-source switch keeps them apart from live and demo data. Each LoLo project and the 9to5 job history becomes an experiment; each LoLo experiment and each 9to5 job becomes a run. Imported work items live in their own datasets and agent rosters, which the experiment builder hides.
- Phase 3: a LoLo experiment counts as a success when LoLo kept it. Its quality is the metric when the metric is a percentage where higher is better. A 9to5 job succeeds when it finished.
- Phase 3: constraints are checked against 95% confidence intervals. "Meets" means the interval clears the limit, "likely" that only the point estimate does. Both count as feasible, and the difference is shown.
- Phase 3: the autonomous loop accepts a change only when the 95% bootstrap CI of the target metric's relative improvement (paired over shared tasks) lies entirely above the per-change target. By default that target is the goal itself. It also needs at least 10 shared tasks and every constraint holding on the point estimate. Holdout validation passes when the constraints hold and the point improvement is positive; otherwise the loop rolls back to the baseline automatically.
- Phase 3: a change to inference settings (max tokens, retries) runs as twin experiments on the same tasks, because one experiment has one set of settings.
- Phase 3: routed configurations snapshot each route's spec, so later edits can't change what a past experiment ran.

- Phase 4: generated documents (ERD, API reference, OpenAPI schema, sample datasets) come from `api/scripts/gen_docs.py`, and CI fails when they drift from the code.
- Phase 4: product events are written in the same transaction as the action they record, and `track()` never raises, so analytics can't break an action. The web app may send only page views; everything else is recorded server-side, where the outcome is known.
- Phase 4: the browser reaches the API at `127.0.0.1:8000` rather than `localhost:8000`. On Windows `localhost` tries IPv6 first, and every new connection to the IPv4-only API waited about 210 ms. CORS allows the web app on both `localhost:3000` and `127.0.0.1:3000`.
- Phase 4: Docker Compose publishes every port on `127.0.0.1` only and starts without a `.env`. The importer mounts default to empty folders in the repository, so a clone never creates folders outside itself; the local setup sets `LOLO_DIR` and `NINETOFIVE_DIR` in `.env`.
- Phase 4: the repository is public on GitHub (`paxos-ai-coder-pm/yardstick`). Commit authorship uses the account's GitHub no-reply address.

## Assumptions

- Anthropic prices are not seeded. A paid model without a price is blocked until one is entered in Settings.
- Demo data uses invented hosted models (`hosted-small`, `hosted-large`) with invented prices, labeled "Simulated".
- The time estimate is conservative for local models: it assumes one call at a time, though LM Studio serves up to 4 in parallel.
- Phase 1 cost tracking covers API fees only. Electricity, hardware and human review costs come with the Phase 2 financial model.

- Phase 2 financial defaults are placeholders to replace with the user's own figures: labor at $50/hour, 15 minutes per manual task or failure, 20% of outputs reviewed for 2 minutes each, and $5,000 implementation. Every one is shown and editable.
- AI explanations use `deepseek-flash`, the cheapest available hosted model.

- LoLo and 9to5 are assumed to run on a Claude subscription, so their cost is "subscription (not metered)". If either ran on a metered API key, the list-price figure would be the real cost; the importer keeps it, so that's a one-line change.
- Holdout validation uses the 7 holdout tasks, fewer than the 10 the statistics rules need, so holdout results are labeled indicative.

- Phase 4: the north star counts a task as within budget when its cost is at or under the task's `max_cost_usd`, and as meeting quality when it has no quality score (deterministic pass/fail) or its score is at or above the experiment's quality threshold.
- Phase 4: with one local user, activation, retention and active-user metrics describe that one user. They become meaningful per user once multi-user sign-in exists.

## Technical debt

- 105 lint warnings for loose `any` types on API payloads in the frontend. Shared response types would remove them.
- 11 `react-hooks/set-state-in-effect` warnings, mostly loading and default-value state in effects.
- The dashboard loads all matching runs into Python to compute metrics. Fine for thousands of runs; would need SQL aggregation for much more.
- The in-memory rate limiter resets on restart and is per process.
- The live-event snapshot is in memory, so a page opened after an API restart shows past runs from the database but not their event log.
- `starlette.testclient` deprecation warning about `httpx`.

- About 200 lint warnings, mostly loose `any` types on API payloads.
- Report charts appear only in the PDF; the Excel export has tables only.

- About 260 lint warnings, mostly loose `any` types on API payloads.
- The autonomous loop runs inside the API's worker. If the API restarts mid-iteration, the run resumes, but an interrupted iteration is recorded as tried and isn't repeated.

- The ROI page's model call takes about 300 to 400 ms, mostly the 5,000-draw Monte Carlo, which loops in Python over `compute()`. Vectorizing it means rewriting the checked financial model; not worth the risk for this gain.
- The failures endpoint takes about 0.5 s on 6,300 runs because it loads every attempted run to group them. SQL aggregation would fix it at larger scale.
- The API container runs as root because it drives the host's Docker socket for the sandbox. The multi-user design moves the sandbox to a separate service.

## Known limitations

- Playground "context window" is recorded but not sent; LM Studio sets context at model load, and hosted APIs fix it per model.
- Agents have no tools in Phase 1. Tool permissions are recorded but there is nothing to permit yet.
- Embedding similarity needs LM Studio's embedding model; without it the dimension shows "unavailable".
- In a custom workflow, an agent's own model must be on the same provider as the experiment arm.
- A per-agent budget stops an agent once it has spent more than its budget. A single call can still go over, because its cost is only known after it returns.
- Optimizer recommendations for prompt-level changes (agent responsibilities, redundant context) can't be validated by an automatic experiment; they need an edit in Agent Studio first.
- 9to5 run logs report no final per-agent output token counts; agents show 0 output and only the run total is exact.

- Product analytics has no satisfaction survey and no record of human review time, so those two business-value metrics say "not collected".
- Many API endpoints have no docstring, so the generated API reference shows the function name as their description.

## Future improvements

- Apply DeepSeek's cache-hit and off-peak prices using the reported cached tokens and timestamps.
- Paired significance tests (Phase 2) next to the bootstrap intervals.
- Trigger 9to5 and LoLo runs from Yardstick (future work per the spec; the importers are read-only).
