# Yardstick progress

Spec: `AI-projects/agents-review/yardstick-spec.xml`. Current phase: **Phase 1 complete (2026-12-12).** Next: Phase 2, advanced analytics.

## Environment (checked 2026-12-12)

- Windows 11, 16 logical CPUs, 31 GB RAM, no NVIDIA GPU.
- Docker 29.4.2 with Compose v5. Docker Desktop had to be started at session start.
- Node 24, npm 12. Python 3.14 system-wide; Python 3.12.13 through uv, matching the Docker image.
- LM Studio server on port 1234 with gemma-3-4b, gemma-4-e4b, gpt-oss-20b and the nomic embedding model.
- No `ANTHROPIC_API_KEY`. DeepSeek became the live default at the user's request; `DEEPSEEK_API_KEY` is set in `.env`.
- Memory is the main constraint. With LM Studio holding a model, Docker and a separate Supabase stack running, Claude Code's memory guard killed the dev servers once. The production web build (`node .next/standalone/server.js`) uses far less memory than `next dev`.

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

Nothing for Phase 1. Phase 2 starts from `kickoff-phase-2.txt`.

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

## Assumptions

- Anthropic prices are not seeded. A paid model without a price is blocked until one is entered in Settings.
- Demo data uses invented hosted models (`hosted-small`, `hosted-large`) with invented prices, labeled "Simulated".
- The time estimate is conservative for local models: it assumes one call at a time, though LM Studio serves up to 4 in parallel.
- Phase 1 cost tracking covers API fees only. Electricity, hardware and human review costs come with the Phase 2 financial model.

## Technical debt

- 105 lint warnings for loose `any` types on API payloads in the frontend. Shared response types would remove them.
- 11 `react-hooks/set-state-in-effect` warnings, mostly loading and default-value state in effects.
- The dashboard loads all matching runs into Python to compute metrics. Fine for thousands of runs; would need SQL aggregation for much more.
- The in-memory rate limiter resets on restart and is per process.
- The live-event snapshot is in memory, so a page opened after an API restart shows past runs from the database but not their event log.
- `starlette.testclient` deprecation warning about `httpx`.

## Known limitations

- Playground "context window" is recorded but not sent; LM Studio sets context at model load, and hosted APIs fix it per model.
- Agents have no tools in Phase 1. Tool permissions are recorded but there is nothing to permit yet.
- Embedding similarity needs LM Studio's embedding model; without it the dimension shows "unavailable".
- Custom architectures can be created through the API but not yet drawn in the UI (Phase 2).
- Recommendations on the dashboard are demo-only until the Phase 3 optimization engine.

## Future improvements

- Apply DeepSeek's cache-hit and off-peak prices using the reported cached tokens and timestamps.
- Paired significance tests (Phase 2) next to the bootstrap intervals.
- Trigger 9to5 and LoLo runs from Yardstick (after the Phase 3 importers).
