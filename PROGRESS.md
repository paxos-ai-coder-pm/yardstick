# Yardstick progress

Spec: `AI-projects/agents-review/yardstick-spec.xml`. Current phase: **Phase 2 complete (2026-12-13).** Next: Phase 3, optimization and integration (start from `kickoff-phase-3.txt`).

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

Nothing for Phase 2. Phase 3 starts from `kickoff-phase-3.txt`.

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

## Assumptions

- Anthropic prices are not seeded. A paid model without a price is blocked until one is entered in Settings.
- Demo data uses invented hosted models (`hosted-small`, `hosted-large`) with invented prices, labeled "Simulated".
- The time estimate is conservative for local models: it assumes one call at a time, though LM Studio serves up to 4 in parallel.
- Phase 1 cost tracking covers API fees only. Electricity, hardware and human review costs come with the Phase 2 financial model.

- Phase 2 financial defaults are placeholders to replace with the user's own figures: labor at $50/hour, 15 minutes per manual task or failure, 20% of outputs reviewed for 2 minutes each, and $5,000 implementation. Every one is shown and editable.
- AI explanations use `deepseek-flash`, the cheapest available hosted model.

## Technical debt

- 105 lint warnings for loose `any` types on API payloads in the frontend. Shared response types would remove them.
- 11 `react-hooks/set-state-in-effect` warnings, mostly loading and default-value state in effects.
- The dashboard loads all matching runs into Python to compute metrics. Fine for thousands of runs; would need SQL aggregation for much more.
- The in-memory rate limiter resets on restart and is per process.
- The live-event snapshot is in memory, so a page opened after an API restart shows past runs from the database but not their event log.
- `starlette.testclient` deprecation warning about `httpx`.

- About 200 lint warnings, mostly loose `any` types on API payloads.
- Report charts appear only in the PDF; the Excel export has tables only.

## Known limitations

- Playground "context window" is recorded but not sent; LM Studio sets context at model load, and hosted APIs fix it per model.
- Agents have no tools in Phase 1. Tool permissions are recorded but there is nothing to permit yet.
- Embedding similarity needs LM Studio's embedding model; without it the dimension shows "unavailable".
- In a custom workflow, an agent's own model must be on the same provider as the experiment arm.
- A per-agent budget stops an agent once it has spent more than its budget. A single call can still go over, because its cost is only known after it returns.
- Recommendations on the dashboard are demo-only until the Phase 3 optimization engine.

## Future improvements

- Apply DeepSeek's cache-hit and off-peak prices using the reported cached tokens and timestamps.
- Paired significance tests (Phase 2) next to the bootstrap intervals.
- Trigger 9to5 and LoLo runs from Yardstick (after the Phase 3 importers).
