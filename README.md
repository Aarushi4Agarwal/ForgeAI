# ForgeAI — The Agent That Builds Agents

> From a brief to a battle-tested agent.

ForgeAI takes a natural-language brief and a folder of knowledge documents, and
autonomously engineers a specialised AI agent. It interviews the requester,
checks that each requirement is groundable in the documents, generates the
agent definition, generates its own evaluation dataset, judges the agent,
diagnoses failures, applies targeted fixes (max. 3 iterations) and delivers a
runnable agent with an honest quality report.

> **Status:** under incremental development. See
> [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for what is implemented
> and tested. Anything not listed there as complete is **pending**.

---

## Architecture (current)

```
frontend/  React + Vite + TypeScript + Tailwind v4   (port 5173)
   │  /api/* proxied by Vite dev server
   ▼
backend/   FastAPI + Pydantic + SQLAlchemy/SQLite    (port 8000)
   │
   ▼
Ollama     local LLM runtime (default model: qwen2.5:3b)
```

Backend layering — routes stay thin; logic lives in services:

| Layer | Folder | Responsibility |
|---|---|---|
| API | `app/api/routes` | HTTP validation, status codes, DI wiring |
| Schemas | `app/schemas` | Pydantic request/response and domain contracts |
| Services | `app/services/*` | Business logic (ingestion, retrieval, evaluation, …) |
| Orchestration | `app/orchestration` | Factory pipeline / stage state machine |
| Core | `app/core` | Config, logging, exceptions, database |
| Prompts | `app/prompts` | Version-controlled LLM prompt templates |

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | 3.10+ | |
| Node.js | 20.19+ | tested with 24.x |
| Ollama | latest | https://ollama.com/download |

## Setup

### 1. LLM runtime

```powershell
# after installing Ollama
ollama pull qwen2.5:3b
ollama serve          # skip if the Ollama desktop app is already running
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt     # includes PyTorch CPU (~200 MB download)
python -m app.scripts.download_models   # caches all-MiniLM-L6-v2 (~90 MB) once
copy .env.example .env          # optional: defaults work out of the box
uvicorn app.main:app --reload --port 8000
```

Interactive API docs: http://localhost:8000/docs

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

## Configuration

All settings are `FORGE_*` environment variables (see
[backend/.env.example](backend/.env.example)). Key ones:

| Variable | Default | Purpose |
|---|---|---|
| `FORGE_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Ollama endpoint (use 127.0.0.1: on Windows `localhost` adds ~2 s per call via IPv6 fallback) |
| `FORGE_LLM_MODEL` | `qwen2.5:3b` | Model used to build and run agents |
| `FORGE_JUDGE_MODEL` | `qwen2.5:3b` | Evaluation judge (set differently to reduce self-preference bias) |
| `FORGE_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Retrieval embeddings |
| `FORGE_MAX_UPLOAD_MB` | `20` | Upload size limit |

No API keys are required. Never commit `backend/.env`.

## Testing

```powershell
cd backend;  .venv\Scripts\python -m pytest       # deterministic, no LLM needed
cd frontend; npm run build                         # type-check + production build
```

## API (implemented so far)

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | API, database, Ollama runtime and model availability with actionable fixes |
| POST | `/api/factory/start` | `{brief, document_ids}` → 202; runs stage 01 + interview in the background |
| GET | `/api/factory/{run_id}/interview` | Interview questions (≤ 5) and answers |
| POST | `/api/factory/{run_id}/answer` | Answers or explicit skips (essential questions can't be skipped) → 202 |
| GET | `/api/factory/{run_id}/requirements` | Draft (with normalisation notes) / approved requirements + approval record |
| POST | `/api/factory/{run_id}/approve` | Human checkpoint: approve the (optionally edited) requirements, then start the pipeline |
| GET | `/api/factory/{run_id}/groundability` | Coverage report (per-topic status, evidence, rule) + grounded scope |
| POST | `/api/factory/{run_id}/resume` | Resume a paused pipeline when a pending stage is implemented → 202 |
| GET | `/api/agents` · `/api/agents/{id}` | Generated agents, versions |
| GET | `/api/agents/{id}/definition` | Validated agent definition (`?version=`, `?download=true` for a file) |
| GET | `/api/tools` | Tool registry catalogue with input/output schemas and restrictions |
| GET | `/api/factory/runs` | Paginated run list (`limit`, `offset`, `status`) |
| GET | `/api/factory/{run_id}/status` | Run state with all nine stages, timings, artifacts, LLM usage |
| GET | `/api/factory/{run_id}/events` | Execution events; pass `after_id` for incremental polling |
| POST | `/api/documents/upload` | Multipart upload (PDF/DOCX/TXT/CSV); validates, extracts and chunks |
| GET | `/api/documents` | The document library (or `?run_id=` for the documents a run used) |
| GET | `/api/documents/{id}` | Metadata, extraction facts and a text preview |
| GET | `/api/documents/{id}/chunks` | Chunks with citation locations and the chunking config used |
| DELETE | `/api/documents/{id}` | Remove a library document (409 if any run used it) |
| POST | `/api/retrieval/search` | Build-or-reuse a knowledge base for `document_ids` and retrieve with `top_k`, `min_score`, `max_per_document` |
| GET | `/api/retrieval/knowledge-bases/{kb_id}` | Knowledge-base manifest (documents, chunking, model, chunk count) |

Errors always use `{"error": {"code", "message", "details"}}`.

## Document ingestion

```
upload → validate (extension, size, file signature) → store original + SHA-256
       → extract into structural segments → chunk → extracted.json + chunks.json
```

| Format | Parser | Segment unit | Citation location |
|---|---|---|---|
| PDF | PyMuPDF | page | `p.3` |
| DOCX | python-docx | heading section (tables included) | `§ Sick Leave` |
| CSV | pandas (`dtype=str`) | row, rendered `column: value; …` | `row 14` |
| TXT | built-in (UTF-8 → Windows-1252 fallback) | `#` heading section | `§ Attendance` |

Chunking (`app/services/ingestion/chunker.py`) packs paragraphs, then sentences,
then word windows, up to `chunk_size`, carrying `chunk_overlap` characters of
trailing context into the next chunk. Chunks never cross a segment boundary.
Because chunking is a pure function of the stored segments plus a
`ChunkingConfig`, the optimizer can re-chunk without re-parsing.

Invalid uploads (wrong type, renamed binary, empty, too large) are rejected
with 4xx and nothing is stored. Files that pass those checks but can't be
extracted (encrypted, corrupt, or scanned PDFs with no text) are kept with
status `failed` and a reason. OCR is not supported.

## Intake: interview, requirements, approval (stages 01–02)

```
POST /start ─► create run, reference documents ─► 202 ─┐ background job "intake"
                 01 Document Inspection: snapshot docs into the run, build knowledge base
                 02 Requirements Analysis: document digest ─► LLM ─► ≤ 5 questions
POST /answer ─► validate ─► 202 ─┐ background job "requirements"
                 LLM ─► RequirementsDocument ─► deterministic normalisation ─► draft
POST /approve ─► (edited) requirements.json + approval.json ─► stage 02 complete
```

**Every LLM call** goes through `StructuredGenerator` (`app/services/llm/structured.py`):
1. The execution budget is checked (`FORGE_MAX_LLM_CALLS_PER_RUN`).
2. The Pydantic schema is sent as Ollama's `format`, with **every property forced
   to `required`**, at a fixed temperature and seed.
3. The output is validated with Pydantic, then with deterministic **semantic
   checks** (`app/services/llm/output_checks.py`).
4. Any problem is fed back to the model verbatim for a retry (max 2), then the
   run fails visibly. There are no silent defaults.
5. Every attempt (prompt, raw response, tokens, timing, prompt version) is
   appended to `logs/llm_calls.jsonl`.

Prompts live in `app/prompts/*.txt`. Each call records the prompt's SHA-256
prefix as its version.

Lessons from running the real `qwen2.5:3b` (each now has a regression test):

| Observed | Fix |
|---|---|
| Question text drifted into Arabic script and leaked `Why? (essential)` | Semantic checks: foreign-script detection relative to the input, annotation leakage |
| `must_refuse_topics` came back empty although the brief said "must not …" | Check: requester prohibition phrases ⇒ refusals required (quoted back to the model) |
| The model **omitted** fields that have defaults, so the check above could never pass | Every schema property is forced `required` for constrained decoding |
| ~2 s extra per call | Default `FORGE_OLLAMA_BASE_URL` is `127.0.0.1` (Windows `localhost` tries IPv6 first) |

Long-running work runs in background jobs (`app/orchestration/jobs.py`).
`run.active_job` shows the UI real progress and prevents concurrent jobs on a run.
Documents form a reusable **library** (many-to-many with runs). A failed run never
locks documents, and documents used by a run cannot be deleted.

## Pipeline and groundability guard (stage 03)

After approval a `pipeline` job walks the stages through a **handler registry**
(`app/orchestration/pipeline.py`). Each pending stage with a handler is started,
run and completed. At the first stage without a handler the run **pauses**
honestly (`pipeline_paused` event) and can be resumed later with `POST /resume`.
On server startup, runs whose job died with the process are failed with
"Interrupted: the server stopped…" instead of showing "working" forever.

Stage 03 checks every must-answer topic (`app/services/groundability/`):

| Retrieval best score | Verifier (LLM) | Status |
|---|---|---|
| < weak (0.30) | not called | **unsupported** |
| ≥ weak | not_covered | **unsupported** |
| ≥ weak | partial | **partially supported** |
| weak … strong (0.45) | covered | **partially supported** |
| ≥ strong | covered | **supported** |

Similarity alone can never mark a topic supported, and neither can the LLM alone.
The verifier cites evidence by label (E1–E3), and labels it wasn't shown are rejected.
`grounded_scope.json` lists answerable topics, partial topics with caveats, and
unsupported topics. It also holds the restrictions the agent generator must put
into the system prompt.

The **Groundability Radar** (`/runs/{id}/groundability`) shows threshold-annotated
coverage bars, a topic × document evidence matrix, the evidence ledger and the
grounded scope. Status colours were checked with a colour-vision validator, and
every status is always shown as icon + label + colour.

## Agent generation and tool registry (stage 04)

Stage 04 turns the approved requirements and the grounded scope into a
validated, self-contained **`AgentDefinition`** (`agent/agent_definition.json`,
an immutable copy in `agent/versions/v1.json`, plus an `AgentVersion` DB row).

- **The LLM writes only the persona** (role description + answering guidelines),
  which is checked so it can't offer refused or not-covered topics or suggest
  "general knowledge". Every safety-relevant section of the system prompt
  (answerable scope, caveats, refusals, not-covered topics, grounding rules,
  citations, tools, output format) is assembled by code from approved data.
- The prompt is stored as **11 named sections** as well as the assembled text, so
  Milestone 09 can make targeted, per-section edits and versions can be diffed.
- **Tool registry** (`app/services/tools/`): `csv_lookup`, `calculator`
  (AST whitelist, no `eval`), `weather` (Open-Meteo, keyless), `current_date`
  (IANA timezones). Each has input/output schemas, usage restrictions and error
  handling. `ToolRegistry.execute` enforces the agent's allow-list and validates arguments.
- **Tool Fit Audit**: rule-based selection with recorded evidence for every tool,
  selected *and* excluded. CSV data → `csv_lookup`; calculation wording + numeric
  data → `calculator`; weather wording → `weather`; date-dependent wording → `current_date`.

## Semantic retrieval

```
documents + ChunkingConfig + embedding model ──► kb_id = sha256(...)  (content-addressed)
  re-chunk segments → embed "filename | location
 text" → FAISS IndexFlatIP (cosine)
  → artifacts/indexes/{kb_id}/ index.faiss · chunks.json · manifest.json

query → embed → exact cosine search → drop < min_score → cap per document → top_k
```

- **Content-addressed knowledge bases:** identical inputs reuse the index; any
  change (a document, the chunking config, the embedding model) yields a new
  `kb_id`, so an index can never silently be stale. The manifest is verified on load.
- **Exact search** (`IndexFlatIP` over normalised vectors): corpora are hundreds
  of chunks, so approximate indexes would only add recall loss.
- **`RetrievalConfig`** (`top_k`, `min_score`, `max_per_document`) is part of
  each agent's definition and is what the optimizer tunes for retrieval misses.
- Embeddings are `sentence-transformers/all-MiniLM-L6-v2` (384-d, CPU). Once
  cached, the model loads with `local_files_only` and needs no network.
- **Known limitation:** MiniLM handles everyday paraphrase ("vacation days" →
  "annual leave") but not specialist jargon ("oil separator" ≠ "purifier").

> **Schema note:** tables are created with `create_all`, which does not alter
> existing tables. After pulling a milestone that changes models, delete
> `backend/forgeai.db` (development data only).

## Persistence model

- **SQLite** holds metadata: runs, stages, events, documents, agents and
  immutable agent versions, evaluation cases, append-only results, and
  optimization iterations. The max of three iterations and the `[0,1]` score
  ranges are enforced by database constraints.
- **Run artifacts** live in `backend/app/artifacts/runs/{run_id}/`
  (`input/`, `requirements/`, `groundability/`, `agent/`, `evaluations/`,
  `optimization/`, `reports/`, `logs/execution.jsonl`). Writes are atomic,
  and paths are validated so they can't escape the run directory.
- **`RunStateManager`** (`app/orchestration/state_manager.py`) is the only
  component that changes run/stage status. It enforces stage order and logs
  every transition.
