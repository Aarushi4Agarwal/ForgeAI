# Development Progress

| # | Milestone | Status |
|---|---|---|
| 01 | Project initialization | ✅ Complete |
| 02 | Backend foundation and database | ✅ Complete |
| 03 | Document ingestion | Pending |
| 04 | Semantic retrieval and vector indexing | Pending |
| 05 | Intake interviewer and requirements generation | Pending |
| 06 | Groundability validation | Pending |
| 07 | Agent generation and tool registry | Pending |
| 08 | Automated evaluation and judging | Pending |
| 09 | Critic and targeted optimization | Pending |
| 10 | Generic agent runtime | Pending |
| 11 | Frontend and backend integration | Pending |
| 12 | Demonstrations, testing and documentation | Pending |

---

## Milestone 01 — Project initialization

**Implemented**
- Modular backend package layout (`api`, `core`, `schemas`, `models`, `services/*`, `orchestration`, `prompts`, `tests`, `artifacts`).
- Environment-driven configuration (`FORGE_*`, `pydantic-settings`) with `.env.example`.
- JSON-lines structured logging.
- Domain exception hierarchy with a uniform JSON error body; stack traces never reach clients.
- SQLAlchemy engine/session/Base for SQLite (foreign keys and WAL enabled).
- Ollama HTTP client with a never-raising health probe.
- `GET /api/health`: reports API, database, Ollama runtime and model availability, with actionable fix commands. Status is `ok`, `degraded` (LLM unavailable) or `down` (DB unusable → HTTP 503).
- React 19 + Vite + TypeScript + Tailwind v4 frontend with the ForgeAI design tokens, DM Sans/DM Mono (self-hosted via fontsource), responsive app shell, breadcrumbs, and a System Status page polling the backend.
- Vite dev proxy for `/api` → `localhost:8000`; typed API client with backend-offline handling.
- shadcn `components.json` and `cn()` helper so shadcn components can be added via CLI later.

**Tests**
- `pytest`: 7 passed. Covers health ok/degraded/model-missing, 404, and the Ollama client against `httpx.MockTransport` (reachable, refused, `:latest` tag matching).
- `npm run build`: type-check + production build succeeded.
- Manual smoke test: uvicorn + Vite dev server; `/api/health` reached through the proxy (HTTP 200, `degraded` because Ollama is not installed on the dev machine); backend stopped → proxy returns 502 → the UI shows its "Backend unreachable" state.

**Known limitations**
- Ollama is not yet installed on the development machine, so LLM health is `degraded`.
- No ORM models yet (Milestone 02). Embedding model availability is not checked yet (Milestone 04).

---

## Milestone 02 — Backend foundation and database

**Implemented**
- ORM models (`app/models`): `FactoryRun`, `RunStage`, `RunEvent`, `Document`, `Agent`, `AgentVersion`, `EvaluationCase`, `EvaluationResult`, `OptimizationIteration`, plus shared enums.
- Database-level guarantees: max **three** optimization iterations (check + unique constraint), scores constrained to `[0, 1]`, result iteration in `0..3`, unique stage per run, unique agent version, cascading deletes.
- `UTCDateTime` column type: rejects naive datetimes and always returns timezone-aware UTC (SQLite drops timezones).
- Immutable `AgentVersion` rows (the basis for prompt versioning) and append-only `EvaluationResult` rows (regressions can't be overwritten).
- Repository layer (`app/repositories`): `RunRepository`, `DocumentRepository`.
- `ArtifactManager`: per-run directory layout, strict run-ID validation, path-traversal protection, atomic JSON/text writes, JSONL append.
- `RunStateManager`: the run/stage state machine. Stages run strictly in order; a stage must be started before it can complete; a failed stage fails the run; terminal runs are frozen; skips need a logged reason; tracks LLM usage.
- `EventLogger`: every event goes to both SQLite (`run_events`) and `logs/execution.jsonl`.
- Endpoints: `GET /api/factory/runs`, `GET /api/factory/{run_id}/status`, `GET /api/factory/{run_id}/events?after_id=` (incremental polling).

**Tests**
- `pytest`: **50 passed** (models/constraints 12, state machine 14, artifact manager 11, API incl. health 13).
- Live smoke test on a fresh database: all 9 tables created; created a run through the state manager and completed stage 01; `/status` and `/events` returned the real state; `execution.jsonl` written; 404/422 error bodies verified.

**Known limitations**
- No endpoint creates runs yet: `POST /api/factory/start` arrives with the interviewer (Milestone 05). Runs are created through `RunStateManager` in tests.
- Schema is created with `create_all`; there are no Alembic migrations yet.
- No frontend changes in this milestone.
