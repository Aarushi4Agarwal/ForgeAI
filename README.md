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
pip install -r requirements.txt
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
| `FORGE_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama endpoint |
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
