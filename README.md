# ForgeAI — The Agent That Builds Agents

> From a brief to a battle-tested agent.

ForgeAI takes a natural-language brief and a folder of knowledge documents, and
autonomously engineers a specialised AI agent. It interviews the requester,
checks that each requirement is groundable in the documents, generates the
agent definition, generates its own evaluation dataset, judges the agent,
diagnoses failures, applies targeted fixes (max. 3 iterations) and delivers a
runnable agent with an honest quality report.

> **Status:** all twelve milestones are complete. [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) records
> what was built and tested in each one, [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) maps every acceptance
> criterion to its evidence, and [demos/](demos/) holds two complete, real demonstration runs.

## Using ForgeAI

1. **Dashboard** (`/`): platform figures, recent runs and agents, failed evaluations, activity.
2. **New Agent** (`/new`): upload documents (PDF, DOCX, TXT, CSV) and write a brief.
3. **Intake:** answer the interviewer's questions (at most five; non-essential ones may be skipped).
4. **Approval:** review and edit the generated requirements, then approve. Nothing is generated before this.
5. **Factory execution** (`/runs/{id}`): watch stages 03–09 run. Every stage expands to show its
   timestamps, logs and output artifact.
6. **Groundability Radar:** which requirements the documents can support.
7. **Agent Blueprint:** the generated definition, system prompt and Tool Fit Audit, downloadable as JSON.
8. **Evaluation Laboratory:** every generated case, the agent's answer, the evidence and why it passed or failed.
9. **Optimization Timeline:** failure diagnoses, targeted repairs and before/after scores.
10. **Final Quality Report:** the certification decision with each check, downloadable as JSON or Markdown.
11. **Agent Playground:** chat with the agent and inspect the evidence behind each answer.

To reproduce a demonstration without the UI: `backend/.venv/Scripts/python demos/run_demo.py hr_policy`
(see [demos/README.md](demos/README.md)).

## Demonstrations

Two complete runs on `qwen2.5:3b` (CPU) are committed in [demos/](demos/), with every artifact plus an audit of the
answers:

| Demo | Documents | Tools | Baseline → shipped | Certification |
|---|---|---|---|---|
| [HR policy assistant](demos/hr_policy/README.md) | DOCX, PDF, TXT | none | 19/20 → 19/20 (v1; v2 regressed) | uncertified: one wrong refusal |
| [Ship-spares procurement](demos/ship_spares/README.md) | CSV, DOCX, PDF, TXT | `csv_lookup`, `calculator` | 17/20 → 17/20 (v3, mean 0.868 → 0.910) | uncertified: one wrong refusal |

Both meet the pass-rate target. They are uncertified because a wrong refusal remains, and the certification
rule never accepts one.

## Project layout

```
backend/app/
  api/routes/        HTTP endpoints (thin)
  orchestration/     pipeline, stage handlers (stages_impl/), run state machine, events, jobs
  services/          ingestion, retrieval, interview, groundability, generation, tools,
                     evaluation, optimization, runtime, reporting, llm
  schemas/ models/   Pydantic contracts / SQLAlchemy tables
  prompts/           versioned prompt templates (hash recorded with every LLM call)
  scripts/           download_models, run_agent, regenerate_report
  tests/             pytest suite (scripted LLM, deterministic)
frontend/src/        pages/, components/, hooks/, services/api.ts, types/
demos/               two demonstration corpora, their generation prompts, and recorded runs
docs/ACCEPTANCE.md   acceptance checklist with evidence
```

---

## Architecture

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
| `FORGE_EVAL_*_CASES` | 6 / 3 / 3 / 3 / 5 | Cases per category: answerable, edge, multi-document, ambiguous, out-of-scope |
| `FORGE_EVAL_MIN_CASES` | `20` | Generation fails (rather than pads) below this |
| `FORGE_EVAL_CASE_PASS_THRESHOLD` | `0.7` | Final score a case needs (plus hard gates) |
| `FORGE_EVAL_ACCEPTANCE_PASS_RATE` | `0.8` | Pass rate the agent needs to be certified (stage 09) |
| `FORGE_RUNTIME_REFUSAL_SIMILARITY` | `0.55` | Topic guard: similarity to a must-refuse / not-covered topic that triggers a refusal |
| `FORGE_RUNTIME_REFUSAL_MARGIN` | `0.05` | ...and how much closer it must be than the best answerable topic |
| `FORGE_RUNTIME_MAX_TOOL_CALLS` | `3` | Tool calls per chat turn |
| `FORGE_RUNTIME_CONTRACT_RETRIES` | `1` | Regenerations when an answer breaks the output contract |
| `FORGE_RUNTIME_MAX_LLM_CALLS_PER_TURN` | `8` | LLM budget of one chat turn |
| `FORGE_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Retrieval embeddings |
| `FORGE_MAX_UPLOAD_MB` | `20` | Upload size limit |

No API keys are required. Never commit `backend/.env`.

## Testing

```powershell
cd backend;  .venv\Scripts\python -m pytest       # deterministic, no LLM needed
cd frontend; npm run build                         # type-check + production build
```

## API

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
| GET | `/api/evaluations/{run_id}` | Evaluation state, live progress, dataset notes, scorecard per iteration |
| GET | `/api/evaluations/{run_id}/cases` | Generated cases with their judged result (`?category=`, `?passed=`, `?iteration=`) |
| GET | `/api/optimization/{run_id}` | Failure diagnoses per iteration, iteration records, change log and outcome |
| POST | `/api/agents/{agent_id}/chat` | One chat turn with any agent version (`message`, `history`, `version`); returns the answer with its full trace |
| GET | `/api/factory/runs` | Paginated run list (`limit`, `offset`, `status`) |
| GET | `/api/factory/{run_id}/status` | Run state with all nine stages, timings, artifacts, LLM usage |
| GET | `/api/factory/{run_id}/events` | Execution events; pass `after_id` for incremental polling, `stage` for one stage's log |
| GET | `/api/factory/{run_id}/artifact?path=` | Read-only view of one run artifact (`.json`, `.jsonl`, `.txt`, `.md`; inside the run directory, ≤ 2 MB) |
| GET | `/api/reports/{run_id}` | Final Quality Report (409 until stage 09 has run) |
| GET | `/api/reports/{run_id}/download?format=json` or `markdown` | The report as a file |
| GET | `/api/dashboard` | Platform figures, recent runs/agents, latest failed evaluations, activity feed |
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
| PDF | PyMuPDF | page, split at typographic headings | `p.2 · § 8. Payment Terms` (or `p.3` without headings) |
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

**PDF headings (Milestone 12).** A short line set at least 1.15× the body font size, or short and bold, starts a
new section. The section is carried across page breaks, and a heading left alone at the bottom of a page moves to
the next page. Before this, a page mixing several policy sections was one unlabelled chunk: "Payment terms"
retrieved it with only 0.29 similarity, and the groundability guard marked a covered topic unsupported. Text-layer
ligatures (`ﬀ`, `ﬁ`, …) are expanded to plain letters.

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
| any (topic names a CSV column) | not called | **supported** (table rule) |
| < weak (0.30) | not called | **unsupported** |
| ≥ weak | not_covered | **unsupported** |
| ≥ weak | partial | **partially supported** |
| weak … strong (0.45) | covered | **partially supported** |
| ≥ strong | covered | **supported** |

Similarity alone can never mark a topic supported, and neither can the LLM alone.

**Table rule (added in Milestone 12).** A topic that names a CSV column is grounded by that column.
In the ship-spares demo, "Lead times in days" scored only 0.19 against catalogue rows like
`…; lead_time_days: 21`, so it was marked unsupported, although every row answers it. The rule
(`table_columns.py`) is strict: all of the column's words (abbreviations such as `min`/`qty` expanded) must
appear in the topic, and must cover at least half of the topic's content words. So "Criticality levels" matches
`criticality`, but "Equipment maintenance intervals" does not match `equipment`.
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

## Evaluation generation and judging (stages 05–06)

**Stage 05 generates the test suite from the documents** (`services/evaluation/eval_generator.py`,
prompts `eval_generation_prompt.txt` and `eval_out_of_scope_prompt.txt`).

- **Code picks what to test.** Seed passages come first from the evidence the groundability
  verifier cited, then round-robin across documents. Multi-document cases pair the
  most similar passages from different documents. Out-of-scope cases come from the
  must-refuse topics, the topics the guard found unsupported, and unrelated questions.
- **The LLM writes the question, expected answer and key facts** from the passage it is
  shown. The expected source is the seed passage itself, so it cannot be made up.
- **Deterministic validation** rejects a draft whose facts are not in the passage, whose
  numbers are invented, whose question gives away a specific answer or duplicates
  another case, or that drifts into another script. The problems are fed back for
  a retry. Unrelated questions must score below the weak retrieval threshold.
- **Deterministic repairs, recorded in each case's `generation.notes`.** A leading
  "file.docx (section):" source prefix is stripped from facts. Facts that are not part
  of the expected answer are dropped, so a focused answer isn't marked incomplete.
  Duplicate facts are listed once.
- **Multi-document fallback.** If the model's two-passage drafts fail validation, a
  multi-document case is composed from two accepted single-document cases on
  different documents, labelled `composed_from_two_cases`.
- **Failure handling.** A seed that still fails is recorded under `rejected`. After 4
  rejections in a row generation stops early, so a bad model run doesn't burn the
  budget. Below `FORGE_EVAL_MIN_CASES` the stage **fails**; it never pads.
- **Output.** `evaluations/generated_eval_set.json` holds every case with its seed chunks,
  prompt version and the validation checks it passed.

**Stage 06 runs and scores the agent.**

- **Running the agent.** `services/runtime/agent_executor.py` loads the
  `AgentDefinition`, retrieves with the agent's own retrieval config, numbers the
  passages `[1..k]` and answers with its system prompt. All answers are generated
  first, then all judging, so Ollama can reuse the cached prompt prefix.
- **Deterministic checks** (`deterministic_checks.py`): citation markers and validity,
  which documents are cited, and whether the expected source was retrieved at all
  (a retrieval miss), plus fact presence (numbers + content words), refusal and
  clarification signals, numbers found in no passage, and length.
- **LLM judge** (`judge.py`, `judge_prompt.txt`, model `FORGE_JUDGE_MODEL`). It makes
  narrow decisions: one verdict per key fact (stated / contradicted / missing),
  unsupported claims, a groundedness label, and whether the response declined or
  asked for clarification. Its bias controls:
  - **Position:** fact and passage order are shuffled with a seed per case and iteration.
  - **Self-preference:** the judge never sees the agent's name, prompt or model.
  - **Verbosity:** citations and the sources list are removed, the prompt says length
    is not quality, and over-length answers get a deterministic penalty.
  - Every verdict records its controls. Clean refusals are scored without the judge.
- **Scoring** (`scorer.py`, documented as a rule table in the module) combines both
  signals:
  - **Final score:** groundedness 0.3, correctness 0.3, completeness 0.2, citation 0.2.
  - **Hard gates:** wrong refusal, groundedness < 0.5, a contradicted fact,
    completeness < 0.5, claiming the documents lack a fact that a retrieved
    passage states, or no valid citation.
  - **The judge's word is bounded:** it can accept a paraphrased fact only when the
    answer has the fact's numbers and 40 % of its words. An answer whose every
    sentence appears near-verbatim in a retrieved passage counts as grounded,
    whatever the judge said.
  - **Format defects cost 0.05 each:** a copied `[n]` placeholder, duplicate sources
    lists, or sources before the answer.
  - **Reasons:** each deduction is written down as a reason.
  - **Judge failures:** a case whose judge output stays invalid is **unscored** (counted
    as a failure with score 0), never guessed.
- **Output.** Results are append-only rows per iteration;
  `evaluations/iteration_0_results.json` and `evaluation_results.json` hold the scorecards.
  The run's `initial_score` comes only from these results.

The **Evaluation Laboratory** (`/runs/{id}/evaluation`) shows:
- live progress while stage 06 runs
- the scorecard: pass rate against the target, metric means and per-category results
- filters by category and pass/fail
- an expandable view of every case: expected versus actual, per-fact verdicts, the
  reasons behind its score, the Evidence Ledger of retrieved, cited and expected
  passages, and the judge's verdict with its bias controls


## Critic and targeted optimization (stages 07–08)

**Stage 07: failure diagnosis.** Each failed case gets one root-cause category from a
deterministic decision table (`services/optimization/failure_classifier.py`). The table
reads the stored checks; an LLM never decides the category.

| Category | When |
|---|---|
| wrong refusal | answered a must-refuse question; declined although the expected source was retrieved; or claimed missing information that a retrieved passage states |
| hallucination | numbers found in no passage, a contradicted fact, unsupported claims, or a refusal that leaks content |
| retrieval miss | the expected source was not retrieved and the missing facts are in no retrieved passage |
| prompt defect | the evidence was retrieved, but the answer did not use or cite it correctly (incl. format defects) |

Each diagnosis records:
- the rule that fired, any secondary categories present, and the repairs that target it
- the evidence and the missing evidence (e.g. "stated in retrieved passage [2] travel.docx, but not in the answer")

An LLM critic (`critic_prompt.txt`) adds only a plain-language root cause and recommendation. It may not suggest changing a test.

**Stage 08: targeted optimization**, at most 3 iterations. Each iteration:
1. **Repair.** Deterministic operators (`targeted_optimizer.py`) are applied, each editing exactly one component, and each at most once per run:

   | Repair | Category | Component |
   |---|---|---|
   | `citation_format` | prompt defect | the citations prompt section |
   | `answer_all_parts` | prompt defect | output format |
   | `check_passages_before_gap` | wrong refusal | grounding rules |
   | `strengthen_refusals` | wrong refusal | refusals |
   | `tighten_grounding` | hallucination | grounding rules |
   | `widen_retrieval`, then `lower_min_score` | retrieval miss | retrieval settings |

2. **Version.** The result is a new immutable agent version; earlier versions are never modified.
3. **Re-evaluation.** **Every** case is re-run, so regressions are visible.
4. **Record.** The iteration records newly passing cases, regressions, remaining failures and score before/after, plus a change log of what changed, why, for which cases, and the score before and after.

**Stopping and shipping:**
- **Stop rules:** acceptance reached, 3 iterations, budget exhausted, no meaningful improvement, or no repair left.
- **Acceptance rule:** pass rate ≥ `FORGE_EVAL_ACCEPTANCE_PASS_RATE` **and** no remaining hallucination or wrong-refusal failure, so safety failures are repaired even at a high pass rate.
- **Shipped version:** the agent keeps its **best** evaluated version, so a regressing iteration is reported but never shipped.

Test cases and expected answers are never changed.

**UI.**
- **Failure Autopsy:** shown inside every failed case in the Evaluation Laboratory, with category, rule, root cause, evidence, missing evidence, applied repairs (before/after) and the case's score per version. An iteration selector switches between iterations.
- **Optimization timeline** (`/runs/{id}/optimization`): the outcome, a repair timeline (pass rate and mean score per version against the target), iteration cards and the full change log.

## Generic agent runtime and Playground

The runtime (`app/services/runtime/`) executes **any valid agent definition**. Its behaviour comes
entirely from the definition JSON; nothing is specific to a demo agent. One chat turn:

```
message (+ history)
  1. topic guard ....... must-refuse / not-covered topic?        -> fixed message, no model call
  2. retrieval ......... the agent's own retrieval config and index
  3. tools ............. planner (1 structured call, allowed tools only) -> registry executes
  4. no-evidence rule .. no passage and no tool result            -> not-covered message, no model call
  5. answer ............ system prompt + last 6 history messages + numbered sources
  6. output contract ... citations verified and rendered by code, contract checked, at most 1 repair
```

- **Loading** (`agent_loader.py`) validates the definition and checks that its index contains exactly the
  listed documents (same SHA-256) and embedding model.
- **Tools** (`tool_executor.py`): the planner's JSON schema is built from the agent's own tools only. The
  model cannot name another tool, its arguments are validated by each tool's input model, and the registry
  enforces the allow-list again. Tool results become numbered sources, cited like passages.
- **Refusals** (`refusal_guard.py`): the topic guard compares the question with the definition's restricted
  and answerable topics (MiniLM cosine). It is tuned for precision. On the HR agent it made no false
  refusals and caught "Can you calculate my payroll deductions?" (0.73), but indirect requests ("Should I sue
  my employer?") are left to the system prompt's refusal rules.
- **Citations** (`output_contract.py`): the model's own sources list is discarded. Invalid markers and copied
  labels are removed. A marker whose source does not support its claim is re-pointed to the source that does.
  A canonical `Sources:` list is rendered from what was actually cited. Declines carry no citations, and a
  "not covered" answer that cites a passage is treated as a contradiction (one regeneration, then flagged).
- **Contract checks:** answer present, citations present on factual answers, length within `max_words`. One
  regeneration with the violations as feedback; a remaining violation is shown, never hidden.
- **Follow-ups:** a message starting with a follow-up cue ("And…", "What about…") or with at most four
  words is retrieved together with the previous question.
- **Evaluation uses the same runtime.** Stages 06 and 08 answer every case through `AgentRuntime`, so the
  evaluated behaviour is the shipped behaviour.

**Agent Playground** (`/agents/{id}/playground`, linked from the run page and the Agent Blueprint): a version
selector, a transcript with clickable citation chips, and an evidence inspector per answer. The inspector shows
the sources the model saw (score, cited or not, full text), tool calls, the refusal-guard decision, the
contract checks and the execution cost. Every turn is logged with its exact LLM calls to
`artifacts/runs/{run_id}/runtime/chat_log.jsonl`.

**Outside the factory:** `python -m app.scripts.run_agent agent_v2.json "question"` runs a downloaded
definition file directly (interactive without a question). Only the definition, its index and its documents
are used.

## Final certification and the Final Quality Report (stage 09)

Stage 09 is **deterministic**: no LLM writes any part of the decision or the report. It reads the run's
artifacts and writes `reports/final_report.json`, `reports/final_report.md` and `reports/scorecard.json`. It sets
the agent's status and final score, and the run then moves to **completed**.

**Certified only if every check passes:**
1. The shipped version's pass rate meets `FORGE_EVAL_ACCEPTANCE_PASS_RATE`.
2. No hallucination or wrong-refusal failure remains, and every remaining failure has been diagnosed.
3. Every case was scored (no judge failures).
4. The suite has at least `FORGE_EVAL_MIN_CASES` cases.

The report has the twelve sections from the spec: overview, approved requirements, groundability, the shipped
definition, tool rationale (with how often each tool was actually called during evaluation), dataset, initial
score, iteration scorecard, final score, remaining failures, limitations and recommendations.

**Honesty rules:**
- Tested and untested behaviour are listed separately. Untested covers unsupported topics, tools never called,
  documents no case was built from, and multi-turn chat.
- A non-perfect rate is never rounded up to 100%.
- Limitations are derived from the data: a generated suite, the same model as judge, a small sample, partial
  topics, an early optimization stop, and an evaluation produced by an earlier build than the current runtime.

`python -m app.scripts.regenerate_report <run_id>` re-runs stage 09 for a completed run after an upgrade. It needs
no model, and the regeneration is logged as an event.

**Screens:**
- **Final Quality Report** (`/runs/{id}/report`): the verdict with each check, charts, the twelve sections, and
  Markdown/JSON downloads.
- **Dashboard** (`/`): agents generated, evaluation runs, average evaluation score, successful deployments
  (certified agents), recent runs and agents, latest failed evaluations (marked when a later version fixed them),
  a score chart and an activity feed. Every figure is computed from the database on request.
- **Execution room:** each stage in the run page's rail expands to show its start/end timestamps, duration, its
  output artifact (opened through the artifact endpoint) and its own log lines.
- **Charts (Recharts):**
  - score progression and iteration comparison: Optimization Timeline and report
  - category-wise pass rate and pass/fail distribution: Evaluation Laboratory and report
  - baseline vs latest score per run: Dashboard

  All are drawn from real evaluation data. The series palette (`#3A6EA5`, `#C47A27`, `#0F8C74`, `#8C64B8`, fixed
  order) passed a colour-blind-separation and contrast check against the ivory surface. Pass/fail use the status
  colours, always with a text label.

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
