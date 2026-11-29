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
| 08 | Automated evaluation and judging | **▶ Next** |
| 09 | Critic and targeted optimization | Pending |
| 10 | Generic agent runtime | Pending |
| 11 | Frontend and backend integration | Pending |
| 12 | Demonstrations, testing and documentation | Pending |

---

# Checkpoint — end of Milestone 06 (2026-11-28)

> Historical snapshot. Milestone 07 has since been completed; see its section at the end of this file.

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
