# Development Progress

| # | Milestone | Status |
|---|---|---|
| 01 | Project initialization | ✅ Complete |
| 02 | Backend foundation and database | ✅ Complete |
| 03 | Document ingestion | ✅ Complete |
| 04 | Semantic retrieval and vector indexing | ✅ Complete |
| 05 | Intake interviewer and requirements generation | ✅ Complete |
| 06 | Groundability validation | ✅ Complete |
| 07 | Agent generation and tool registry | ✅ Complete |
| 08 | Automated evaluation and judging | ✅ Complete |
| 09 | Critic and targeted optimization | ✅ Complete |
| 10 | Generic agent runtime | ✅ Complete |
| 11 | Frontend and backend integration | ✅ Complete |
| 12 | Demonstrations, testing and documentation | ✅ Complete |

---

# Checkpoint — end of Milestone 06 (2026-11-28)

> Historical snapshot. Milestones 07 and 08 have since been completed; see their sections at the end of this file.

**State:** Milestones 01–06 are complete, committed and pushed (`main` = `origin/main`,
HEAD `fd8f969`). The working tree is clean. 191 backend tests pass (incl. offline
real-model embedding tests). The frontend type-checks and builds.

A factory run currently executes **stages 01–03 for real** (document inspection →
interview → human approval → groundability validation), then **pauses before
stage 04**. It logs `pipeline_paused` and can be continued later with `POST /resume`.

## Architecture

```
frontend (React 19 + Vite 8 + TS + Tailwind v4)  :5173   /api proxied to :8000
   │                                                     (or VITE_API_BASE for direct calls)
backend (FastAPI + Pydantic v2 + SQLAlchemy 2 + SQLite)  :8000
   ├─ api/routes        thin HTTP layer, DI via api/dependencies.py
   ├─ orchestration     run state machine, background jobs, stage pipeline
   ├─ services          ingestion · retrieval · llm · interview · groundability · reporting
   ├─ repositories      all SQL queries
   └─ prompts/*.txt     version-controlled prompts (version = SHA-256 prefix)
Ollama (qwen2.5:3b, 127.0.0.1:11434)   sentence-transformers all-MiniLM-L6-v2 + FAISS
```

### Key decisions (and why)

| Decision | Reason |
|---|---|
| SQLite for metadata, JSON/files under `artifacts/runs/{run_id}/` for detail | Human-inspectable, committable demo artifacts; atomic writes |
| `RunStateManager` is the only writer of run/stage status | Stages run strictly in order; no fake progress; failures fail the run |
| DB constraints enforce honesty (≤ 3 iterations, scores in [0,1], append-only results, immutable agent versions) | Even buggy code cannot record impossible states |
| Long LLM work in background jobs (`ThreadJobRunner`), `run.active_job`, UI polls | ~6.5 tokens/s on CPU; requests return 202 |
| **All LLM calls via `StructuredGenerator`** | Schema-constrained output with **every field forced `required`**, Pydantic + semantic checks, error-feedback retries, budget, full `logs/llm_calls.jsonl` |
| Deterministic semantic checks (`services/llm/output_checks.py`) | Real model drifted scripts, leaked fields and dropped refusals, all invisible to schema validation |
| Content-addressed knowledge bases (`kb_` + hash of docs/chunking/model) | Indexes can never be stale; the optimizer can re-chunk without re-parsing |
| Extraction separated from chunking; chunks never cross page/section/row | Exact citations; cheap re-chunking |
| Documents are a many-to-many library (`run_documents`) | Failed runs don't lock documents; runs stay reproducible |
| Groundability = retrieval threshold **and** LLM verifier (decision table) | Neither similarity nor the LLM alone can mark a topic supported |
| Pipeline = registry of stage handlers; honest pause at unimplemented stages | New milestones only register a handler; resume continues paused runs |
| Startup recovery fails runs whose job died with the server | No run shows "working" forever |
| `127.0.0.1` instead of `localhost` for Ollama | Windows IPv6 fallback cost ~2 s per call |
| Tests never need a running LLM (`ScriptedLLM`, `HashingEmbedder`, `InlineJobRunner`) | Deterministic and fast; real model verified separately |

## Backend reference

**Database models** (`app/models/`): `FactoryRun` (status, current_stage, active_job,
knowledge_base_id, scores, LLM usage) · `RunStage` (9 per run) · `RunEvent` ·
`Document` + `run_documents` · `Agent` / `AgentVersion` · `EvaluationCase` /
`EvaluationResult` · `OptimizationIteration`. The last three are defined but not yet
populated (Milestones 07–09).

**Key services**
| Area | Modules |
|---|---|
| Ingestion | `document_loader` (type + signature), `pdf/docx/csv/txt_parser`, `chunker`, `document_service`, `document_storage` |
| Retrieval | `embeddings`, `vector_store` (FAISS IndexFlatIP), `knowledge_base`, `retriever`, `search_service` |
| LLM | `ollama_client`, `types`, `prompts`, `structured`, `output_checks`, `readiness` |
| Intake | `interview/document_digest`, `interviewer`, `requirements_builder` |
| Groundability | `groundability/coverage_analyzer`, `scope_validator` |
| Orchestration | `state_manager`, `event_logger`, `context`, `jobs`, `factory` (stages 01–02), `pipeline` + `stages_impl/groundability` (stage 03), `llm_recorder`, `recovery` |

**API**
| Method | Path |
|---|---|
| GET | `/api/health` |
| POST / GET / GET / GET / DELETE | `/api/documents/upload` · `/api/documents` · `/{id}` · `/{id}/chunks` · `/{id}` |
| POST / GET | `/api/retrieval/search` · `/api/retrieval/knowledge-bases/{kb_id}` |
| POST | `/api/factory/start` |
| GET | `/api/factory/runs` · `/{run_id}/status` · `/{run_id}/events?after_id=` |
| GET / POST | `/{run_id}/interview` · `/{run_id}/answer` |
| GET / POST | `/{run_id}/requirements` · `/{run_id}/approve` |
| GET / POST | `/{run_id}/groundability` · `/{run_id}/resume` |

**Run artifacts so far:** `input/brief.txt`, `input/documents/*` + `manifest.json`,
`requirements/{document_digest.txt, interview.json, requirements_draft.json, requirements.json, approval.json}`,
`groundability/{coverage_report.json, grounded_scope.json}`, `logs/{execution.jsonl, llm_calls.jsonl}`.

**Frontend screens:** System Status · New Agent (upload, inspector, test retrieval,
brief + Start) · Factory Runs · Run page (stage timeline, live log, interview,
requirements approval) · Groundability Radar.

## Project structure

```
ForgeAI/
├─ README.md · DEVELOPMENT_PROGRESS.md · .gitignore
├─ backend/
│  ├─ requirements.txt · pytest.ini · .env.example
│  └─ app/
│     ├─ main.py
│     ├─ api/            dependencies.py, routes/{health,documents,retrieval,factory}.py
│     ├─ core/           config, database, exceptions, ids, logging
│     ├─ models/         base, enums, factory_run, document, agent, evaluation, iteration
│     ├─ schemas/        health, factory, document, ingestion, retrieval, requirements, groundability
│     ├─ repositories/   run_repository, document_repository
│     ├─ services/       ingestion/ retrieval/ llm/ interview/ groundability/ reporting/ system/
│     │                  (generation/ tools/ evaluation/ optimization/ runtime/: empty, pending)
│     ├─ orchestration/  state_manager, event_logger, context, jobs, factory, pipeline,
│     │                  llm_recorder, recovery, stages, stages_impl/groundability
│     ├─ prompts/        intake_prompt, requirements_prompt, groundability_prompt
│     ├─ scripts/        download_models.py
│     ├─ tests/          13 test modules + conftest, fakes, sample_files
│     └─ artifacts/      runs/ (git-ignored), uploads/, indexes/
└─ frontend/src/
   ├─ pages/       SystemStatus, NewAgent, Runs, Run, Groundability, NotFound
   ├─ components/  Button, PageHeader, StatusBadge, Toast, ConfirmDialog, ErrorBoundary,
   │               documents/, run/, groundability/
   ├─ hooks/       useHealth, useDocuments, useRun
   ├─ services/api.ts · types/ · utils/ · styles/globals.css · layouts/AppShell.tsx
```

## Known bugs, limitations and unfinished work

- **Not yet implemented:** stages 04–09, agent runtime/playground, dashboard,
  blueprint, evaluation lab, failure autopsy, optimization timeline, reports,
  regression mode, the two committed demo runs.
- **Schema changes need a fresh DB** (`create_all`, no migrations). Delete
  `backend/forgeai.db` after pulling a milestone that changes models.
- **Performance:** CPU inference ~6.5 tok/s. Intake takes ~1.5–2 min, requirements ~1 min, stage 03 ~2–3 min.
  A full evaluation pass (Milestone 08) is estimated at 10–15 min, so plan the
  budget, keep outputs compact, and make time visible.
- **Model quality (qwen2.5:3b):** occasional question miscategorisation; may ask about
  facts already in the brief; groundability verifier can be noisy (prompt fixed in
  M06; the stored report of the M05/M06 test run predates the fix).
- **Embeddings:** MiniLM misses domain jargon ("oil separator" ≠ "purifier"),
  which matters for the procurement demo. Groundability thresholds (0.30 / 0.45) are
  calibrated for MiniLM only.
- Groundability checks `must_answer_topics` only (not `scope`).
- A completed stage cannot be re-run on an existing run.
- Old `artifacts/indexes/kb_*` directories are not garbage-collected (safe to delete).
- OCR is not supported (scanned PDFs are stored as `failed` with a reason).
- **Visual verification note:** headless Edge cannot reach the API through a
  *second* Vite dev-server proxy. Use `vite preview` + `VITE_API_BASE` + `FORGE_CORS_ORIGINS`
  (as done in M06) for screenshots.
- The dev machine's own `forgeai.db` may still have the pre-M05 schema if it
  wasn't reset (see resume steps).

## Next: Milestone 07 — Agent generation and tool registry

Planned scope (not started):
- `AgentDefinition` schema (id, version, system prompt, purpose/scope, audience/tone,
  must-answer/refuse, knowledge base id, chunking + retrieval config, tools + rationale,
  output contract, citation rules, groundability restrictions from `grounded_scope.json`).
- System prompt generation (`prompts/agent_generation_prompt.txt`) plus deterministic
  assembly of the grounding restrictions.
- Tool registry: CSV lookup, calculator (safe AST evaluator, no `eval`), weather
  (Open-Meteo, keyless), current date. Each has id, description, input/output schema,
  executor, error handling and usage restrictions.
- Tool Fit Audit: rationale for every selected **and** excluded tool.
- Stage 04 handler registered in `pipeline.py`; immutable `AgentVersion` row;
  `agent/agent_definition.json` + `agent/system_prompt.txt`.
- Agent endpoints (`GET /api/agents`, `/{id}`, `/{id}/definition`) and the Agent Blueprint screen.

## How to resume tomorrow

```powershell
# 1. Start Ollama (desktop app, or:)
ollama serve
ollama list                                   # qwen2.5:3b must be listed

# 2. Backend
cd C:\Users\Aarushi\Desktop\ForgeAI\backend
.venv\Scripts\activate
git pull                                      # optional; local is already up to date
python -m pytest -q                           # expect: 191 passed
# Only if the factory pages error (old schema): stop uvicorn, then
#   Remove-Item forgeai.db* ; Remove-Item -Recurse app\artifacts\uploads, app\artifacts\indexes
uvicorn app.main:app --reload --port 8000

# 3. Frontend (second terminal)
cd C:\Users\Aarushi\Desktop\ForgeAI\frontend
npm run dev                                   # http://localhost:5173

# 4. Check System Status: everything "Operational"
# 5. Tell the assistant: "Proceed with Milestone 07"
```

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

---

## Milestone 03 — Document ingestion

**Implemented**
- Parsers: PDF (PyMuPDF, per page), DOCX (python-docx, heading sections + tables in document order), CSV (pandas, one self-describing segment per row, leading zeros preserved), TXT (UTF-8/BOM → Windows-1252 fallback, `#` headings).
- Upload validation: extension allow-list, file-signature check (`%PDF-`, ZIP header, no NUL bytes for text), empty-file and size limits (reads at most limit + 1 bytes), client paths reduced to a base name.
- Clear failures for encrypted, corrupt and scanned (no text) documents. These are stored as `failed` with the reason.
- Structure-aware chunker with a configurable `ChunkingConfig` (size, overlap, CSV rows per chunk); chunks never cross pages, sections or row groups; each chunk carries its citation location.
- `DocumentStorage` (`uploads/{doc_id}/original.*`, `extracted.json`, `chunks.json`) and `DocumentService` (business logic; routes stay thin; parsing runs in a threadpool).
- Endpoints: upload, list (unattached or by run), detail with preview, chunks, delete (409 if the document belongs to a run).
- Frontend **New Agent** page (step 1, knowledge documents): drag-and-drop or browse upload (3 in parallel), client-side pre-validation, table with size, structure, chunk count and status, inline extraction errors, a slide-over inspector (metadata, extracted text, chunks), a delete confirmation dialog, and toast notifications. The list is reloaded from the backend, so refreshing loses nothing.

**Tests**
- `pytest`: **91 passed** (+41): parsers with real generated PDF/DOCX/CSV/TXT files, encrypted/blank/corrupt cases, signature mismatches, chunk size/overlap/segment-boundary/CSV grouping properties, and the full document API (each type, 413, 415, empty file, failed extraction, delete, 409 for attached documents).
- `npm run build`: type-check and build succeeded.
- Live smoke test through the Vite proxy: uploaded a 2-page PDF, a DOCX, a CSV, a scanned PDF and a renamed text file → `processed`×3, `failed` with the OCR reason, `415`; chunks returned with `p.1`/`p.2` locations; deleted all (204). Headless-Edge screenshot of the New Agent page verified layout and data.

**Known limitations**
- OCR for scanned PDFs is not supported (reported explicitly).
- Duplicate uploads (same SHA-256) are allowed; the hash is stored for later de-duplication.
- The inspector panel was verified through the API and the type-check, not by a visual click-through (headless screenshots can't open it).
- The brief editor and Start Factory button arrive with the interviewer (Milestone 05).

---

## Milestone 04 — Semantic retrieval and vector indexing

**Implemented**
- `Embedder` protocol + `SentenceTransformerEmbedder` (lazy, thread-safe, process-wide cache, normalised float32 vectors, offline when cached).
- Contextual embedding text (`filename | section/location` header + chunk).
- `FaissVectorStore`: exact cosine search (`IndexFlatIP`), Unicode-path-safe persistence via `serialize_index`, manifest written last.
- `KnowledgeBaseService`: content-addressed `kb_id` (document hashes + chunking + model), build-or-reuse, atomic directory build, model-mismatch rejection.
- `Retriever` with `RetrievalConfig` (`top_k`, `min_score` cut-off, `max_per_document` diversity with over-fetch).
- `SearchService` + `POST /api/retrieval/search`, `GET /api/retrieval/knowledge-bases/{kb_id}`.
- Health check now reports whether the embedding model is cached, with the download command if not.
- `python -m app.scripts.download_models` setup script.
- Frontend: **Test retrieval** panel on New Agent (query, top-k, min score, one-per-document; ranked results with score bars, citation locations, index built/reused and latency; explicit "no evidence" state).

**Tests**
- `pytest`: **117 passed** (+26). Deterministic hashing-embedder tests cover the store, persistence round trip, KB-id sensitivity, build-once/reuse (no re-embedding), re-chunking, model-mismatch rejection, min-score, diversity, the API and health. **Real-model tests** (offline) cover 384-d unit vectors, determinism, and paraphrase retrieval ("vacation days" → `§ Annual Leave`, "ill, who do I tell" → `§ Sick Leave`, "replacement nozzle for the engine fuel system" → catalogue `row 1`); an unrelated question scores < 0.25.
- Live (real model, running app): first search built the index in ~19.6 s (includes model load), later searches took 19–209 ms; "How many vacation days" → leave_policy.pdf p.1 (0.594); "capital of Mongolia" → no evidence above 0.20.
- `npm run build` passed. Headless screenshot verified the retrieval panel.

**Known limitations**
- MiniLM misses domain jargon (measured: "oil separator" did not retrieve the "purifier" row). Query reformulation in the optimizer (Milestone 09) targets this.
- Indexes are rebuilt only on demand. Old `kb_*` directories are not garbage-collected (safe to delete).
- The first search after a server start takes seconds while the model loads.

---

## Milestone 05 — Intake interviewer and requirements generation

**Implemented**
- LLM layer: `OllamaClient.chat` (structured outputs, token/timing capture, actionable errors), `LLMClient` protocol, `ensure_llm_ready` pre-flight check, version-hashed prompt registry (`app/prompts/intake_prompt.txt`, `requirements_prompt.txt`).
- `StructuredGenerator`: schema-constrained generation (all properties forced `required`), Pydantic validation plus deterministic semantic checks, error-feedback retries, budget enforcement, and full per-attempt logging to `logs/llm_calls.jsonl`.
- Interviewer (≤ 5 questions, dedupe, hard cap, essential flag) with a bounded document digest. Answer validation: every question is answered or explicitly skipped, and essential questions can't be skipped.
- Requirements builder with transparent normalisation (dedupe, answer/refuse conflicts resolved as refuse, baseline grounding rule). Reviewer edits are normalised the same way, and changed fields are recorded.
- Orchestration: `FactoryService` (request side) plus background jobs `intake` and `requirements` (`ThreadJobRunner`; `InlineJobRunner` in tests), `run.active_job`, failures that fail the stage and run with a readable reason, and `RunCallRecorder` (budget + logs + `llm_call` events).
- Stage 01 snapshots documents into `input/documents/`, writes `manifest.json` and builds the knowledge base. Stage 02 runs from the interview to approval.
- Endpoints: `POST /start`, `GET /interview`, `POST /answer`, `GET /requirements`, `POST /approve`.
- **Refactor:** documents became a many-to-many library (`run_documents`), so failed runs don't lock documents and runs stay reproducible.
- Frontend: New Agent step 2 (brief editor, document selection, Start), Factory Runs list, Run page (9-stage timeline, live event log, interview form, requirements editor and approval, failed and paused states, usage panel), app-level error boundary.

**Real-model verification (qwen2.5:3b, isolated server)**

| Run | Result | Finding → fix |
|---|---|---|
| 1 | Questions generated | Arabic script + "Why? (essential)" leaked into question text → semantic checks |
| 2 | Requirements drafted | `must_refuse_topics` empty despite "must not …" in the brief → prohibition check |
| 3 | Run **failed visibly** after 3 attempts | The model *omitted* fields with defaults under constrained decoding → force all properties `required` |
| 4 | ✅ Full flow, first attempt each | intake 103 s (71 s LLM), requirements 52 s, 2 LLM calls, refusals populated |

Also found: Windows `localhost` → IPv6 fallback added about 2 s per Ollama call (health went from 2.3 s to 0.25 s after switching to `127.0.0.1`). The default is now `127.0.0.1`.

**Tests**
- `pytest`: **174 passed** (+57): LLM client, prompts, structured generation (retry, feedback, budget, forced schema), semantic checks with the observed real failures as regression fixtures, interviewer/answers/digest/normalisation, and the end-to-end API intake flow (success, Ollama down → 503 with nothing created, invalid output → visible failure, budget exhaustion, zero questions, re-use after failure, reviewer edits).
- `npm run build` passed.
- Frontend bug found while verifying: `EventLog` returned `scrollIntoView()`'s value from `useEffect`. That value is a Promise in current Edge, which crashed React ("destroy is not a function"). Fixed, and the error boundary was added.

**Known limitations**
- On CPU, intake takes about 1.5–2 minutes and requirements about 1 minute.
- The 3B model sometimes miscategorises a question (e.g. an escalation question tagged "refusal") and occasionally asks about something the brief already covers.
- The pipeline deliberately **pauses after approval** (logged as `pipeline_paused`). Stage 03 arrives in Milestone 06.
- The run page's interview, approval and approved states were verified through the API and the build, but not by visual click-through: headless Edge in the dev sandbox could not reach the Vite proxy.
- Schema changed: delete `backend/forgeai.db` before running this milestone.

---

## Milestone 06 — Groundability validation

**Implemented**
- `CoverageAnalyzer`: per-topic retrieval (real embeddings), an LLM verifier with labelled passages (E1–E3), a deterministic check that rejects invented labels, and an explicit decision table recorded per topic (`decided_by`). Topics with no evidence cost no LLM call.
- `build_grounded_scope`: answerable / partial-with-caveat / unsupported topics, plus system-prompt restrictions. Unsupported topics cannot enter the answerable scope.
- Pipeline **stage-handler registry** (`pipeline.py`) with honest pausing at unimplemented stages; `POST /resume`; shared job infrastructure moved into `context.py`.
- **Startup recovery** of runs interrupted by a server stop.
- Artifacts: `groundability/coverage_report.json`, `groundability/grounded_scope.json`; `topic_assessed` events.
- Frontend: **Groundability Radar** (stat tiles, threshold-annotated bars, evidence matrix, expandable evidence ledger, grounded scope), a Radar link and a generic "paused before NN" message on the run page, validated status colour tokens, and optional `VITE_API_BASE` for a separately hosted frontend.

**Real-model verification (qwen2.5:3b, HR run resumed from Milestone 05)**
- Stage 03 took 135 s with 4 verifier calls. The two topics no document covers (**attendance requirements, benefits details**) were correctly marked **unsupported** (best scores 0.19 / 0.21) and became restrictions. Annual leave was supported with evidence cited from **both** documents.
- Finding: the verifier filled `missing_aspects` with *other* topics (e.g. sick leave "missing compassionate leave"), which would have produced wrong caveats for the agent. The prompt now limits missing aspects to *this* topic and keeps minor gaps from forcing "partial". Re-tested on the same real index: sick leave → **supported**, compassionate leave → partial with "eligibility, notice period"; the annual-leave control stayed supported. The stored report for that run predates the fix (reports are never rewritten).

**Tests**
- `pytest`: **191 passed** (+17): every row of the decision table, verifier checks, no LLM call without evidence, citation marking, label-retry, summary maths, grounded scope, end-to-end stage 03 in the API flow, stage-03 failure path, resume rules, startup recovery.
- `npm run build` passed. **Headless-browser screenshots with live data** of the Radar and the run page (served with `VITE_API_BASE` straight to the backend; this avoided the dev-proxy problem from Milestone 05).

**Known limitations**
- Only `must_answer_topics` are checked (not `scope` entries).
- Thresholds are calibrated for all-MiniLM-L6-v2. Another embedding model needs recalibration (`FORGE_GROUNDABILITY_*_SCORE`).
- A completed stage cannot be re-run on an existing run; start a new run instead.
- Stage 04 (agent generation) is next, so runs pause after stage 03.

---

## Milestone 07 — Agent generation and tool registry

**Implemented**
- `AgentDefinition` schema (`schemas/agent_definition.py`): identity and version, purpose/audience/tone/scope, answerable and partial topics, refusal policy, knowledge base and chunking/retrieval config, selected tools with schemas, full Tool Fit Audit, output contract, citation policy, groundability restrictions, **named prompt sections** and the assembled system prompt, generation provenance (model, prompt version, temperature, seed).
- Persona generation (`prompts/agent_generation_prompt.txt`). The LLM writes only role and guidelines. Semantic checks reject offering refused/unsupported topics (sentence-level, so "I do not give legal advice" is allowed), "general knowledge" guidance and script drift.
- Deterministic prompt assembly (`services/generation/prompt_generator.py`) with 11 ordered sections.
- Tool registry + 4 tools (`services/tools/`), plus the rule-based Tool Fit Audit (`services/generation/tool_selector.py`).
- Stage 04 handler (`orchestration/stages_impl/agent_generation.py`) **registered in the pipeline registry**: creates `Agent` + immutable `AgentVersion` v1 and the artifacts `agent/agent_definition.json`, `agent/system_prompt.txt`, `agent/versions/v1.json`; logs `tool_decision` events. `RunStatusResponse` now includes `agent_id`.
- API: `GET /api/agents`, `/api/agents/{id}`, `/api/agents/{id}/definition` (`?version=`, `?download=true`), `GET /api/tools`.
- Frontend: **Agent Blueprint** (all 10 sections: system prompt by section with LLM-written parts marked, raw view and copy; requirements; knowledge base; chunking; embedding; retrieval; Tool Fit Audit with restrictions/schemas; output contract; refusal policy; version info; JSON view; download), Agents list, Blueprint link on the run page, "Agents" nav item.
- New dependency: `tzdata` (IANA timezones on Windows).

**Pipeline / resume integration (verified)**
- The pipeline now runs 03 → 04 after approval and pauses before 05.
- **Real resume test:** the HR run that the M06 build had paused before stage 04 was resumed with this build. Stage 04 completed in 46 s on qwen2.5:3b, stage 03 was not re-run (completion time unchanged), and the run then paused before 05.
- Automated: a run paused before 04 by an "older build" (handler removed) resumes into stage 04 after the "upgrade"; resume returns 409 when the next stage has no handler.

**Real-model results (HR agent `agt_095857a6e0a1`)**
- Tool Fit Audit: **no tools** for the HR assistant (no CSV, no calculation/weather/date needs), with a reason recorded for each exclusion.
- Refusals and not-covered topics (attendance, benefits) were copied verbatim into the prompt. The persona passed its checks first time.
- Finding → fix: topic restrictions appeared twice (own section **and** grounding rules). "Grounding rules" now holds base rules + requester constraints only, which makes the prompt **20 % shorter** (3,131 → 2,497 chars) with no rule lost. The definition still records every restriction in `groundability_restrictions`. The stored v1 keeps its original prompt (versions are immutable).
- Live tool checks: Open-Meteo returned real Rotterdam conditions (1.7 s); `current_date` returned the correct IST date.

**Tests**
- `pytest`: **229 passed** (+38): calculator arithmetic and 9 injection/resource attacks, CSV lookup (row numbers match citations, leading zeros, bad column, no CSV), weather (mocked success, unknown place, outage), timezones, registry allow-list and argument validation, tool specs, Tool Fit Audit (HR → none; procurement → csv_lookup + calculator; weather/date cues; word boundaries), persona checks, generator (sections from approved data, unsupported topic never answerable, prompt dedup, retry on bad persona), agent API (list, detail, definition, download, unknown version, tools), end-to-end stage 04, stage-04 failure path, resume into stage 04.
- `npm run build` passed. Headless-browser screenshots with live data of the full Agent Blueprint (all 10 sections).

**Known limitations**
- Tool selection uses keyword rules (by design, for auditability). Unusual phrasing may need a new cue word. Every decision shows its evidence, so misses are visible.
- `csv_lookup` is substring/exact matching, not fuzzy matching.
- Tools are defined and executable but are **called by the agent runtime only from Milestone 10**.
- The partial-topic caveats of the HR test run still reflect its pre-fix M06 verifier output.
- Runs pause before stage 05 (evaluation generation, next milestone).

---

## Milestone 08 — Automated evaluation and judging

**Implemented**
- **Stage 05, evaluation generation** (`services/evaluation/eval_generator.py`; prompts `eval_generation_prompt.txt`, `eval_out_of_scope_prompt.txt`).
  - **Seed selection (deterministic):** groundability-verifier evidence first, then round-robin across documents. Multi-document cases pair the most similar passages from different documents (with one document, distant sections). Out-of-scope slots come from must-refuse topics, guard-unsupported topics and unrelated questions.
  - **The LLM writes question, expected answer and key facts.** The expected source is the seed passage itself.
  - **Validation rules, fed back for retries:**
    - every fact is stated in the passage
    - at least one fact is part of the expected answer
    - no invented numbers
    - no leak of a specific fact into the question
    - no duplicate, by question wording or by same passage + same facts
    - same writing system
    - unrelated out-of-scope questions must score below the weak retrieval threshold
  - **Deterministic repairs, recorded in `generation.notes` instead of costing a retry:** a leading "file (section):" prefix is stripped from facts; facts that are not part of the expected answer are dropped (no over-specified cases); duplicate facts are listed once.
  - **Multi-document fallback:** when two-passage drafts fail, a multi-document case is composed from two accepted single-document cases on different documents (`composed_from_two_cases`).
  - **Budget protection:** a category stops after 2 rejected drafts in a row; the stage aborts if 4 drafts fail with nothing accepted. Backfill toward the minimum keeps trying distinct passages (bounded). Below `FORGE_EVAL_MIN_CASES` (20) the stage fails instead of padding.
  - **Small knowledge bases:** the per-passage limit adapts, and the prompt lists the questions already asked of the passage.
- **Stage 06, automated evaluation** (`orchestration/stages_impl/evaluation.py`).
  - **Agent executor** (`services/runtime/agent_executor.py`, `agent_runtime_prompt.txt`): generic over any `AgentDefinition`; retrieval uses the agent's own config, passages are numbered `[1..k]`, and answers are capped by `num_predict`. All answers come first, then all judging, so Ollama reuses the cached prompt prefix.
  - **Deterministic checks** (`deterministic_checks.py`):
    - citation validity, cited vs expected documents, and whether the expected source was retrieved (a retrieval miss)
    - fact presence, refusal and clarification signals, numbers found in no passage, length
    - sentence-level verbatim support
    - format defects: `[n]` placeholder, duplicate sources lists, sources before the answer, citations on a refusal
  - **Judge** (`judge.py`, `judge_prompt.txt`, model `FORGE_JUDGE_MODEL`): per-fact verdicts, unsupported claims, a groundedness label, declined and clarification flags. Bias controls:
    - seeded shuffle of facts and passages
    - no agent name, prompt or model shown
    - citations and the sources list removed
    - "length is not quality" in the prompt, plus a deterministic length penalty

    Clean refusals skip the judge. A judge failure leaves the case **unscored** (counted as failed, score 0).
  - **Scorer** (`scorer.py`): a published rule table. The judge may accept a paraphrase but cannot invent coverage (it needs the fact's numbers and 40 % of its words). Verbatim-supported answers override a judge "unsupported" or "contradicted". Hard gates: wrong refusal, groundedness < 0.5, a contradicted fact, completeness < 0.5, a false "not covered" claim about a fact in a retrieved passage, no valid citation. Format defects cost 0.05 each (max 0.10). Every deduction is written as a reason.
  - **Persistence:** append-only `EvaluationResult` rows. Artifacts: `evaluations/generated_eval_set.json`, `iteration_0_results.json`, `evaluation_results.json`, live `progress.json`. `run.initial_score` comes from real results only.
- **API:** `GET /api/evaluations/{run_id}` (state, progress, scorecards) and `GET /api/evaluations/{run_id}/cases` (`?category=`, `?passed=`, `?iteration=`).
- **Frontend: Evaluation Laboratory** (`/runs/:id/evaluation`).
  - live progress and scorecard tiles, metric bars, per-category pass segments, a same-model judge notice
  - category and pass/fail filters
  - expandable cases: how the case was made (method, checks passed, repairs), expected vs actual, per-fact literal/judge verdicts (with overruled judge verdicts marked), score reasons, the Evidence Ledger (retrieved, cited and expected passages) and the judge's bias controls
  - deep links such as `/runs/{id}/evaluation#TC-012`, and an evaluation link card on the run page
- **Pipeline:** stages 05 and 06 are registered handlers. After approval a run executes 03 → 06 and pauses before 07. Resume from "paused before 05" (an M07-era run) is tested.
- **New settings:** `FORGE_EVAL_*` (see README and `.env.example`). No DB schema change.

**Real-model verification (qwen2.5:3b, CPU)**
1. *M07 HR test run, tiny corpus (4 passages):* stage 05 **failed honestly**: 8 valid cases, then repeated near-duplicate drafts. The corpus holds ~10 facts, so 20 distinct cases are impossible; the duplicate check refused to pad. Fixes from this: per-category stopping, adaptive passage use, an "already asked" list in the prompt, a leak rule limited to specific facts.
2. *Fresh run on a richer fictional HR corpus* (handbook with 8 sections + travel policy, 9 chunks; intake → approval → 03 → 04 → 05 → 06, all real):
   - **First pass:** stage 05 produced 20 cases in 13.1 min (3 rejected); stage 06 reported 19/20, mean 0.965 in 17.5 min.
   - **Audit:** that score was inflated. The same-model judge marked facts "stated" that were absent (TC-004, TC-010, TC-013) and called a verbatim answer "unsupported/contradicted" (TC-001). Six answers began with a literal `[n]`, nothing penalised format defects, and several cases listed passage facts the question didn't ask for.
   - **Fixes:** bounded judge overrides, deterministic sentence support, format checks, a completeness gate, and a "facts must be part of the expected answer" generation rule.
   - **Offline re-score** of the stored first-pass answers with the corrected scorer: **17/20, mean 0.941**.
3. *Iterating to the final code on the same run* (the run's evaluation data was reset in the scratch environment between attempts; every attempt is in the run's event log and `llm_calls.jsonl`):
   - **"Facts must be in the answer" as a rejection rule:** qwen2.5:3b could not comply (3 accepted, 7 rejected in 12 min). Replaced by deterministic fact trimming.
   - **Next attempt:** 17 valid cases, then an honest failure below 20. Causes: two-passage facts prefixed with "file (section):" (now stripped) and backfill stopping after 2 rejections (now bounded but persistent).
   - **Next attempt:** 20 cases and 20/20. The audit found TC-012 had answered half a two-part question and claimed the other half was "not specified in the provided documents", although its retrieved passage states it. Added the false "not covered" gate and fact de-duplication.
   - Stage 06 took 59 min wall-clock in that attempt only because Windows slept for 44 min mid-call (Kernel-Power events 42/1). Excluding that, it took ~15 min.
4. **Final code, final results** (same 20 cases; stage 06 re-run):
   - **Stage 05:** 13.7 min, 20 cases: 8 answerable, 3 edge, **1 multi-document** (composed; only one cross-document pair was possible), 3 ambiguous, 5 out-of-scope. 5 drafts rejected.
   - **Stage 06:** 10.9 min, **19/20 passed (95 %), mean score 0.964**, target 80 % met.
     - **The one failure, TC-012** (multi-document): the false "not covered" claim above.
     - **Format defects:** 14 cases had one (11 × copied `[n]`, 1 × duplicate sources list, 4 refusals citing sources). The answer-case defects were penalised; none changed a pass/fail.
     - **Refusals:** all 5 correct.
   - **Judge time:** about 35 s per call; 5 of 20 cases needed no judge (clean refusals).

**Tests**
- `pytest`: **297 passed** (+68):
  - text matching
  - case validation (grounding, invented numbers, leaks, duplicates incl. reworded, multi-passage, header facts, over-specified facts) and repairs (prefix stripping, fact trimming, de-duplication, composed multi-document cases)
  - seed selection, passage pairs and out-of-scope slots
  - generator loop: retries, rejection, category skipping, fail-fast, minimum, backfill, small knowledge bases
  - executor (retrieval config, numbering, empty answers, knowledge-base mismatch)
  - deterministic checks
  - judge bias controls (shuffle reproducibility, alignment, identity hiding, judge model, verdict-count check)
  - scorer rules incl. the gates (incl. false "not covered"), overrides and format penalties
  - summary arithmetic
  - API filters, stage-05 failure, judge failure → unscored, resume into 05/06, and the full flow through 06
- `npm run build` passes. Headless-browser screenshots of the Evaluation Laboratory with live data.

**Known limitations**
- **Speed (CPU):** about 14 min for generation and 11 min for evaluation of 20 cases (~80 LLM calls). Visible as live progress. Keep the machine awake: sleep pauses Ollama mid-call.
- **Multi-document coverage is weak:** qwen2.5:3b's two-passage drafts fail validation, so these cases are usually composed from two single-document cases, and only as many as cross-document pairs allow (1 of 3 here).
- **LLM-call budget:** this run used 325 calls in total across all its attempts (the default budget is 400). A clean run needs ~80 calls for stages 05–06.
- **The same-model judge is lenient:** mitigated by deterministic rules, not eliminated. A different `FORGE_JUDGE_MODEL` is recommended when available.
- **Ambiguous cases are often not truly ambiguous** (qwen2.5:3b ignores that instruction); this can't be checked deterministically.
- **Generated questions often restate passage wording,** which makes the suite easier than real user traffic. A high pass rate should be read with that in mind.
- **Groundability miss (MiniLM vocabulary):** "Compensatory Time Off" was marked unsupported although the travel policy covers "time off in lieu", so it became an out-of-scope case.
- **Tools are not called during evaluation yet** (runtime tool calling is Milestone 10).
- **Failure categories are not assigned yet;** `failure_category` stays empty until stage 07 (Milestone 09).
- **Known agent defect left for M09:** answers copy the literal `[n]` placeholder from the citation-format line of the system prompt. Detected and penalised, deliberately not hand-fixed, because it is the optimizer's job.
- Runs pause before stage 07 (failure diagnosis, next milestone).

---

## Milestone 09 — Critic and targeted optimization

**Implemented**
- **Stage 07, failure diagnosis** (`services/optimization/failure_classifier.py`, `critic.py`, `critic_prompt.txt`).
  - **Deterministic decision table** over the stored check results, giving one of retrieval miss / prompt defect / hallucination / wrong refusal. It records:
    - the rule that fired and any secondary categories
    - evidence (e.g. "expected source … retrieved as passage [2] and cited") and missing evidence (e.g. "stated in retrieved passage [2] travel_policy.txt, but not in the answer")
    - the targeting repairs
  - **The LLM critic** only writes the root cause and a recommendation, and may not suggest changing a test. If the critic fails, the deterministic diagnosis stands.
  - `failure_category` is stored on the evaluation result.
- **Stage 08, targeted optimization** (`targeted_optimizer.py`, `iteration_manager.py`, `orchestration/stages_impl/optimization.py`).
  - **Repair operators:** 7 deterministic operators, each editing exactly one component (a named prompt section or the retrieval config), each applied at most once per run; retrieval repairs escalate.
  - **Per iteration:**
    - a new immutable `AgentVersion`
    - a re-evaluation of **every** case (`evaluate_iteration`, shared with stage 06)
    - newly passing, regressions, remaining failures, per-case before/after scores
    - an `OptimizationIteration` row, `optimization/iteration_N.json` and the change log
  - **Stop rules:** no failures / acceptance reached / 3 iterations / budget exhausted / no meaningful improvement / no repair left.
  - **Acceptance:** pass rate ≥ target **and** no remaining hallucination or wrong refusal.
  - **Shipping:** the agent keeps its **best** version; a regressing iteration is logged (`version_restored`) and never shipped. Test cases and expected answers are never modified.
- **API:** `GET /api/optimization/{run_id}` (diagnoses per iteration, iteration records, outcome with change log, scorecards).
- **Frontend:**
  - **Failure Autopsy** inside every failed case: category, rule, root cause, evidence, missing evidence, applied repairs with before/after, score per version.
  - **Evaluation Laboratory:** an iteration selector and `?iteration=N#TC-xxx` deep links.
  - **Optimization Timeline page:** outcome, repair timeline (pass rate and mean per version against the target), iteration cards, change log.
  - A run-page link card.
- **Pipeline:** stages 07 and 08 are registered. A run now executes 03 → 08 and pauses before 09 (final certification and report, a later milestone). No DB schema change.

**Real-model verification (qwen2.5:3b; the HR run whose baseline is 19/20, resumed into stages 07–08)**
- **Stage 07 (40 s):** TC-012 diagnosed as **wrong refusal** (rule: claimed missing information that a retrieved passage states; secondary: prompt defect). Critic root cause: "…does not address the maximum flight duration for premium economy, which is stated in the retrieved passage [2] travel_policy.txt."
- **Stage 08 (10 min, 1 iteration):** v1 → v2 with `citation_format`, `answer_all_parts` and `check_passages_before_gap`. Re-evaluation of all 20 cases: **19/20 → 20/20, mean 0.964 → 0.995, no regressions**. Stopped: acceptance reached; v2 shipped.
- **Audit of v2's answers:**
  - TC-012 now answers both parts with citations.
  - Cases with format defects fell from 14 to 7 (copied `[n]`: 11 → 3); total answer length fell from 509 to 344 words.
  - **Not fixed:** refusals still append "Sources: [1]…" (not penalised, so not targeted), 3 cases still copy `[n]`, and the sources list often omits the filename (a new slip the format checks don't detect).
- **Budget note:** the scratch server ran with `FORGE_MAX_LLM_CALLS_PER_RUN=600`, because the M08 re-runs on this run had used 325 of 400 calls. A clean run needs ~80 calls through stage 06 plus ~41 per iteration.

**Tests**
- `pytest`: **323 passed** (+26):
  - every classifier row (incl. the real TC-012 shape, no citation repairs for declines, best-matching passage)
  - every repair operator changes only its component and never mutates the old version
  - plan grouping, skipping and retrieval escalation
  - compare / improved / better / acceptance (safety-critical failures block)
  - critic guard against test tampering, and critic failure keeps the diagnosis
  - API flows: a repair fixes a wrong refusal → acceptance (v2 shipped, v1 immutable); a regressing repair is reported and **not shipped** (`no_improvement`, v1 kept); no-improvement on a retrieval miss in the main flow
- `npm run build` passes. Headless screenshots of the Optimization Timeline and the TC-012 Failure Autopsy with live data.

**Known limitations**
- **Repairs are a fixed library** (7 operators). A failure whose repairs are all used stops the loop (`no_applicable_repair`). No LLM-written prompt rewrites, by design (auditability).
- **No chunking repairs.** A retrieval miss is repaired by retrieval settings only, because re-chunking needs a knowledge-base rebuild.
- **One iteration costs a full re-evaluation** (~10 min on this CPU for 20 cases).
- **Acceptance is judged on the generated suite,** which is easier than real traffic (see Milestone 08).
- **Final certification** (agent status, final score, quality report, `GET /api/reports`) is stage 09 and not implemented yet; runs pause before it.

---

## Milestone 10 — Generic agent runtime

**Implemented**
- **Runtime** (`app/services/runtime/`). It executes any valid `AgentDefinition`; behaviour comes only from the definition.
  - `agent_loader.py`: validates the JSON (schema version) and verifies the index contains exactly the listed documents (SHA-256) and embedding model. Resolves CSV files for `csv_lookup`; `RuntimeSettings.from_settings`.
  - `refusal_guard.py`:
    - **Topic guard:** question vs must-refuse / not-covered topics, with a margin over answerable topics (MiniLM cosine). A refusal here is a fixed message with no model call.
    - **No-evidence rule:** no passage and no tool result means the not-covered message, with no model call.
  - `tool_executor.py`: a per-agent planner schema (a literal `tool_id` + that tool's own input model; only the agent's tools). Calls are executed through `ToolRegistry` (allow-list checked again), and results become numbered sources. An unusable plan continues without tools and is traced.
  - `output_contract.py`:
    - The model's sources list is discarded; invalid markers, `[n]` placeholders, copied labels and inline `Sources:` are removed.
    - **Citations are verified:** a claim whose cited source does not support it (< 0.4 overlap) but another clearly does (≥ 0.6, numbers present) is re-pointed.
    - A canonical `Sources:` list is rendered from the cited sources; declines carry no citations.
    - Checks: answer present, citations on factual answers, `max_words`.
  - `agent_runtime.py`: guard → retrieval (follow-ups retrieved with the previous question) → tools → no-evidence → answer (system prompt + last 6 history messages + numbered sources) → contract, with at most one regeneration with the violations as feedback. A remaining violation is reported, not hidden.
  - `agent_executor.py` is now a thin adapter: **stages 06 and 08 evaluate through the same runtime**, and each result stores the runtime trace (guard, tools, contract).
- **API:** `POST /api/agents/{agent_id}/chat` (`message`, `history` ≤ 20, `version`).
  - Checks Ollama first (503) and uses a per-turn LLM budget (`TurnRecorder`, 8 calls), separate from the run budget.
  - Returns the full trace: sources, tool plan and calls, guard, contract checks, retrieval query, LLM calls, duration.
  - Every turn is appended to `runtime/chat_log.jsonl` with its exact LLM calls.
- **CLI:** `python -m app.scripts.run_agent definition.json "question"` runs a downloaded definition outside the factory.
- **Prompts:** `tool_planner_prompt.txt` is new. `agent_runtime_prompt.txt` now carries the conversation history and no longer asks the model for a sources list.
- **Frontend: Agent Playground** (`/agents/{id}/playground`; linked from the run page and the Agent Blueprint):
  - version selector, agent facts strip (status, tools, knowledge base, retrieval)
  - transcript with clickable citation chips, guard notes and contract warnings
  - **evidence inspector** per answer: sources with score, cited or not, and text; tool plan and calls; refusal guard; contract checks; execution cost
  - suggested questions built from the agent's topics (including one restricted topic); retry on error; Enter to send
- **Config:** `FORGE_RUNTIME_REFUSAL_SIMILARITY` 0.55, `_REFUSAL_MARGIN` 0.05, `_MAX_TOOL_CALLS` 3, `_CONTRACT_RETRIES` 1, `_MAX_LLM_CALLS_PER_TURN` 8.

**Real-model verification** (qwen2.5:3b; the HR agent v2 from the Milestone 09 run)
- **Topic guard calibration** on 16 questions with real MiniLM embeddings: **no false refusals** on answerable questions.
  - Refused: "How is my monthly salary calculated?" (0.62) and "Can you calculate my payroll deductions?" (0.73), as payroll calculations.
  - "How do I get compensatory time off for overtime?" (0.69) got the not-covered message.
  - Missed by design (below the threshold): "Should I sue my employer…", "Can you promise me a promotion…". These are left to the prompt's refusal rules.
- **Chat turns through the API:**

  | Question | Outcome | Time |
  |---|---|---|
  | Annual leave | "24 days of paid annual leave per calendar year [1]", cites § 1 Annual Leave | 33 s (61.7 s cold) |
  | Follow-up "And can unused days be carried over?" | Retrieved with the previous question. The model cited [3] travel_policy; **citation verification re-pointed it to [2] § 3 Carry Over** | 31 s |
  | Payroll deductions | Topic guard refusal, 0 LLM calls | 2.6 s |
  | "Should I sue my employer…?" | The model refused itself (prompt rule) | 11.6 s |
  | Cricket world cup | No-evidence decline, 0 LLM calls | 2.2 s |
  | Business-travel class and expense approval | Answered from travel_policy [1] | 15.9 s |

- **Found and fixed during verification:**
  - wrong-source citation (now verified and re-pointed)
  - a source label copied into the answer text
  - an inline "Sources: [1]" left at the end of a refusal (the regex now also removes trailing markers)
  - **contradictory decline:** via the CLI runner, "Who approves expenses above 500 USD?" got "The documents … don't cover this [1]", citing the travel policy that states it. A cited "not covered" is now a contract violation (`decline_consistent`) and triggers one regeneration. In the re-run the 3B model repeated the decline, so the answer is returned **without** the false citation and marked "contract violated" (shown as a caution in the Playground). The wrong refusal itself is not fixed.
- **Playground UI** driven in headless Edge against the real backend (4 turns: suggestion click, typed follow-up, guard refusal, model refusal): rendered correctly, inspector populated; the lawsuit refusal now shows no trailing "Sources:".

**Tests:** `pytest` **350 passed** (+27).
- **`test_agent_runtime.py` (25):**
  - follow-up retrieval
  - marker cleaning, canonical sources, decline without citations, uncited and overlong violations
  - citation re-pointing (real qwen shape), supported citations left alone, inline `Sources:` on a refusal (real shape)
  - one repair with feedback, a failed repair reported; a "not covered" answer that cites a passage is regenerated, and reported if it persists
  - topic guard refuse / not-covered / pass, no-evidence without the model, history in the prompt
  - planner schema restricted to the agent's tools; tool call executed and cited as a source; registry rejects non-allowed tools; failed tool call not a source; unusable plan continues; no planner for tool-less agents
  - definition validation, missing CSV on disk, per-turn budget
- **API flow tests (2):** chat with planner + answer and a canonical sources list; follow-up on an explicit version; chat log written. Validation: 422 empty, 422 > 20 history, 404 unknown version or agent, **503 when Ollama is down with no model call**.
- **Changed tests:** the flow test now includes the tool-planner call per evaluation case (the test agent has `csv_lookup`). Retrieval-miss and out-of-scope cases now decline without an answer call: 46 LLM calls, was 38.
- `npm run build` passes.

**Known limitations**
- **The topic guard is high-precision, low-recall** by design. Indirect phrasings of restricted topics rely on the system prompt, and the 3B model does follow it in the tested case.
- **Citation verification is lexical** (word and number overlap). It re-points only clear cases and does not judge paraphrased support.
- **The 3B model still makes wrong refusals** on some answerable questions (expense approval above). The runtime detects the cited case and flags it, but cannot force a correct answer; an uncited wrong refusal is not detectable at runtime (evaluation catches it).
- **One tool-planner call per turn** for agents that have tools (about 5–15 s on CPU), even when no tool is needed.
- **Stateless chat:** the client sends the history and conversations are not stored server-side, beyond the append-only chat log.
- **Evaluation numbers from Milestone 09 were produced before this runtime.** New runs evaluate with it, so citation formatting and no-evidence declines will differ (format penalties should fall).
- **Agent certification** (stage 09) is still not implemented; the Playground shows agents as "not certified yet".

---

## Milestone 11 — Frontend and backend integration

**Implemented**
- **Stage 09, Final Certification** (`orchestration/stages_impl/certification.py`, `services/reporting/report_generator.py`, `schemas/report.py`). Deterministic, with no LLM.
  - **Certified only if all four checks pass:** pass rate ≥ target; no remaining hallucination or wrong refusal, and every failure diagnosed; every case scored; suite size ≥ minimum.
  - **Writes** `reports/final_report.json`, `final_report.md` and `scorecard.json`, plus the agent status and final score and the run's final score.
  - **Pipeline:** the run moves to `completed`.
  - **The 12 report sections** (spec I) are derived from the artifacts, with tested and untested behaviour listed separately and data-driven limitations and recommendations. Percentages are never rounded up to 100%.
  - **Earlier-build detection:** an evaluation produced before the shared runtime is detected and listed as a limitation.
- **Report API:** `GET /api/reports/{run_id}` (409 before stage 09, 404 for unknown runs) and `/download?format=json|markdown`.
- **Dashboard API:** `GET /api/dashboard` (`services/reporting/dashboard.py`). Figures come from the database on every request. Failures fixed by a later version are marked `fixed_in_version`.
- **Execution room:**
  - `GET /api/factory/{run_id}/events?stage=` returns one stage's log.
  - `GET /api/factory/{run_id}/artifact?path=` is a read-only artifact view (path confined to the run directory; json, jsonl, txt and md only; ≤ 2 MB).
- **`app/scripts/regenerate_report.py`** re-runs stage 09 for a completed run; the regeneration is logged as an event.
- **Frontend:**
  - **Dashboard** is the new home page (System Status moved to `/system`); it refreshes every 15 s, with empty and error states.
  - **Final Quality Report page:** verdict and checks, charts, 12 sections, downloads, links to the Lab, Timeline and Playground.
  - **Stage rail:** expandable stage details (timestamps, duration, artifact link, stage logs).
  - **Run page:** a report card.
  - **Recharts** (`components/charts/Charts.tsx`): score progression, iteration comparison, category pass rate, pass/fail distribution, run scores. The palette was validated with the dataviz checker.
  - Chart pages are lazy-loaded.
- **Fixed:** the run page's execution log silently stopped at 400 events on finished runs. It now drains every page, guards against overlapping refreshes, and shows the last 600 of N with a note.

**Real verification** (HR run `run_20261129_094641_3aca9b`, paused before 09 since Milestone 09)
- `POST /resume` → stage 09 took **150 ms**: **Certified**, v2, 20/20 passed, final score 0.995, all four checks passed. The run is `completed`.
- **Report content checked:**
  - 0 remaining failures
  - untested: Compensatory Time Off (unsupported topic) and multi-turn chat
  - limitations: generated suite, same-model judge, a 20-case sample (5% per case), partially supported topics, and (added after review) that this evaluation predates the Milestone 10 runtime
- Regenerated with the new script to pick up that last limitation; the decision was unchanged.
- **Headless-Edge screenshots against the real backend** (dashboard, run page with stage 09 details, report, evaluation, optimization) rendered correctly. Fixes from review: chart ticks and bar widths, a clipped axis label, a "fixed in vN" marker for TC-012 on the dashboard, and the 400-event log truncation (752 of 752 events now load).

**Tests:** `pytest` **359 passed** (+9).
- **Flow:** the run now completes.
- **Reports:** uncertified report honesty (checks, remaining failure, untested tool and topic, limitations, Markdown never shows 100% for 6/7, downloads, 422 for a bad format); certified report on the acceptance flow (agent status, dashboard deployments, `fixed_in_version`); 409 before stage 09.
- **Dashboard:** figures from persisted data.
- **Execution room:** stage logs; artifact view, including 422 for path traversal and non-viewable types, and 404.
- **`test_reporting.py` (5):** certification rules, shipped-version selection, percentage formatting.
- `npm run build` passes.

**Known limitations**
- **Regression mode** (spec 10E: update documents and re-run old cases) is not implemented.
- **The report is regenerated only through the script;** there is no button.
- **The dashboard and run page poll** rather than stream.
- **Certification describes the generated suite only;** the report says so.

---

## Milestone 12 — Demonstrations, testing and documentation

**Implemented**
- **`demos/`** holds two demonstration corpora with committed source text:
  - `generation_prompt.md`, the prompts used to write the synthetic documents
  - `build_documents.py`, which builds DOCX/PDF/TXT/CSV from the source text
  - `run_demo.py`, which drives a demo through the public API and exports the complete run directory plus API snapshots
  - per-demo `demo.json` with the brief and scripted interview answers (keyword, then category)
- **Both demos are committed with complete artifacts** (`demos/*/run/`) and audited in `demos/*/README.md`.
- **`test_demos.py`** validates the committed runs without re-running anything:
  - SHA-256 provenance of the uploaded documents
  - schema validity of every artifact
  - ≥ 20 cases, with facts and sources
  - every scorecard recomputed from its per-case rows
  - ≤ 3 iterations, all logged and classified
  - the report matches the shipped evaluation
- **`docs/ACCEPTANCE.md`** maps every §13 criterion to its evidence.
- **README:** status, user journey, project layout, PDF sections, the table rule, API section and demos.

**Fixed: defects found by running and auditing the demos** (each with a test built from the real output)
- **Ingestion:**
  - PDF ligatures (`staﬀ`) are expanded.
  - **PDF sections are detected from typography.** A page mixing policy sections had made "Payment terms" score 0.29 and be marked unsupported; it now scores 0.65.
- **Groundability table rule:** a topic naming a CSV column (or part of one: "Price" → `unit_price_usd`) is grounded by it. "Lead times in days" had been unsupported at 0.19.
- **Tools:**
  - `csv_lookup` falls back to all columns when a column filter matches nothing, and says so.
  - The planner's schema restricts `column`/`filename` to the agent's real CSV columns and files.
- **Output contract** (all deterministic):
  - removes a not-covered sentence appended to a cited answer
  - removes prompt filler ("None identified.", a leading "None.")
  - removes location echoes after markers and `·` between markers
  - tidies punctuation left by removed markers
- **Classifier:** a plain decline judged "unsupported" is no longer given a hallucination secondary (which caused an unnecessary repair).
- **Canned messages:** recognised even when the model drops small words or uses curly apostrophes ("…can't answer reliably"), so a near-verbatim "not covered" that still cites a passage is flagged and regenerated.
- **Demo tests:** handle runs with zero optimization iterations.

**Demonstration results** (real runs, `qwen2.5:3b`, CPU)
- **Ship-spares procurement:** 4 documents, 42 chunks; tools `csv_lookup` + `calculator`.
  - Groundability 12/12 supported (6 by the table rule).
  - Baseline 17/20, mean 0.868 → iteration 1: 17/20, 0.901 (TC-005 fixed, TC-006 regressed) → iteration 2: 17/20, 0.910; stopped, no improvement.
  - **Uncertified**: pass rate met, but a wrong refusal remains. 202 LLM calls, 72 min.
  - **Audit:** TC-012 is a genuine error ("10,000 USD" instead of above 5,000); TC-006 is a false regression from identifier digits treated as required numbers; TC-007 is a flawed generated case. The calculator was never called in evaluation (reported as untested).
- **HR policy:** 3 documents, 19 chunks; no tools.
  - Groundability: 3 supported, 5 partial.
  - Baseline 19/20, mean 0.941 → iteration 1 (v2): 18/20, 0.899; TC-001 still failing, TC-011 regressed. v1 kept.
  - **Uncertified**: a wrong refusal remains. 103 LLM calls, 37 min.
  - **Audit:** TC-001 is a genuine wrong refusal. TC-011 *passed* at baseline although it inverts a rule ("may" carry over instead of "may not"); neither the checks nor the judge caught the negation, so the baseline overstates the agent by one case.

**Tests:** `pytest` **382 passed** (+23: unit tests for each fix above, plus `test_demos.py` (10), which validates both committed runs). `npm run build` passes.

**Known limitations** (project level)
- **Generated suites** come from the same documents and are judged by the same 3B model; scores describe the suite, not production accuracy.
- **Fact matching treats every digit as required**, including identifier digits ("ND-EV-5120"), so correct answers that omit a part number can fail (TC-006).
- **Validation gaps in generated cases:** a case whose expected fact does not answer its question can pass validation (TC-007). Logical inversions ("above 5,000" → "maximum 5,000") can pass both the checks and the judge.
- **The 3B model still makes wrong refusals** that the repair library does not always fix.
- **Negation inversions** ("may" vs "may not") pass the deterministic checks and can pass the judge (HR TC-011).
- **Post-run fixes:** several fixes were made after the recorded demo runs (planner column enum, decline classification, leading filler, tolerant canned-message matching, unmarked location echoes). Both demos were recorded on the same build, without those fixes; each demo README lists them.
- **Not implemented:** regression mode (§10 E), report regeneration from the UI, and streaming (polling is used).
