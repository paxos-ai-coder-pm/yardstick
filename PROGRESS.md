# Yardstick progress

Spec: `AI-projects/agents-review/yardstick-spec.xml`. Current phase: **Phase 1, functional MVP**.

## Environment (checked 2026-12-12)

- Windows 11, 16 logical CPUs, no NVIDIA GPU.
- Docker 29.4.2 with Compose v5. Docker Desktop was not running at session start and had to be launched.
- Node 24, npm 12, pnpm available. Python 3.14 system-wide; Python 3.12.13 installed through uv for local development, matching the Docker image.
- LM Studio server running on port 1234 with `google/gemma-3-4b`, `openai/gpt-oss-20b` and `text-embedding-nomic-embed-text-v1.5`. Only gemma was loaded at start.
- `ANTHROPIC_API_KEY` is not set, so live runs in this phase use LM Studio.

## 9to5 roster (read from `vikrants-dev-studio`)

manager (Maya) briefs, architect (Asha) plans two non-overlapping work packages, dev-1 and dev-2 (Ben, Chloe) build in parallel, tester-api (Diego), tester-ui (Emma) and tester-edge (Farid) check in parallel, reviewer (Grace) gives the final verdict. Yardstick's eight-agent architecture copies this order. One adaptation: Yardstick's reviewer also writes the final answer, because benchmark tasks need a single graded output.

## Phase 1 plan

Tasks run roughly in this order. Each has its acceptance check.

| # | Task | Depends on | Done when |
|---|---|---|---|
| 1 | Repo, Docker Compose (postgres, api, web), env template | | `docker compose up` starts all three |
| 2 | Database models and Alembic migration | 1 | migration applies on a clean Postgres |
| 3 | Provider layer: LM Studio (OpenAI-compatible), Anthropic, generic OpenAI-compatible, mock; model discovery | 2 | real call to LM Studio returns text and token counts |
| 4 | Agent architectures (1, 2, 4, 8 agents) and the stage runner | 3 | eight-agent run on LM Studio produces a trace per agent |
| 5 | 30 benchmark tasks, at least 20 deterministic | | all reference answers pass their own graders |
| 6 | Evaluation engine: deterministic graders, code sandbox, embedding similarity, judge rules | 3, 5 | unit tests for every grader |
| 7 | Pricing, budget ledger, pre-run estimate, caps | 2 | tests for block, confirm and exhaust paths |
| 8 | Job table worker, experiment executor, pause/resume/cancel, restart recovery | 4, 6, 7 | experiment survives an API restart |
| 9 | WebSocket live events | 8 | UI graph updates while a run executes |
| 10 | Demo data: 10+ labeled experiments | 2 | dashboard renders with no keys |
| 11 | Frontend: shell, dashboard, playground, experiment builder, agent studio, live graph, comparison, settings, benchmarks | 3-10 | workflow steps 1-9 pass by hand |
| 12 | Tests: pytest for backend, Playwright smoke for frontend | all | green |

## Completed

(nothing yet)

## Pending

Everything in the plan above.

## Architectural decisions

- No Celery or Redis. A `jobs` table in Postgres with an asyncio worker inside the API process, as the spec requires.
- Database types stay portable (JSON rather than JSONB) so unit tests can run on SQLite.

## Assumptions

- Anthropic prices are not seeded with numbers. A paid model with no price entered is "unpriced", which blocks paid runs until a price is entered in Settings. This follows the spec rule that missing pricing never counts as zero.

## Technical debt

## Known limitations

## Future improvements
