# Development Progress

| # | Milestone | Status |
|---|---|---|
| 01 | Project initialization | ✅ Complete |
| 02 | Backend foundation and database | ✅ Complete |
| 03 | Document ingestion | ✅ Complete |
| 04 | Semantic retrieval and vector indexing | ✅ Complete |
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
