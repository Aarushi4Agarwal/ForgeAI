"""Run a demonstration end to end through the ForgeAI API, then export its artifacts.

Usage (backend running with Ollama available; from the repository root):

    backend/.venv/Scripts/python demos/run_demo.py hr_policy
    backend/.venv/Scripts/python demos/run_demo.py ship_spares --api http://localhost:8000/api

What it does, using only public endpoints (exactly what a user does in the UI):

1. uploads ``demos/<demo>/documents/*`` and starts the factory with the brief in ``demo.json``;
2. answers the interviewer's questions like a user would: the first ``keyword_answers`` entry
   whose words appear in the question, otherwise the ``interview_answers`` entry for the
   question's category; a question with neither is skipped (a user may skip non-essential ones);
3. approves the generated requirements **unchanged** (the draft is recorded as approved);
4. waits for all nine stages, printing every stage transition;
5. exports the run to ``demos/<demo>/run/``: the complete run directory (``artifacts/``) plus API
   snapshots (``api/``: status, all events, evaluation overview and cases per iteration,
   optimization overview, agent and definitions, final report).

Nothing is edited or filtered: a failed stage is exported as failed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import httpx

DEMOS = Path(__file__).resolve().parent
REPO = DEMOS.parent
DEFAULT_RUNS_DIR = REPO / "backend" / "app" / "artifacts" / "runs"
POLL_SECONDS = 10


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.http = httpx.Client(timeout=120)

    def get(self, path: str, **params) -> dict:
        response = self.http.get(f"{self.base}{path}", params=params)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: dict | None = None, **kwargs) -> dict:
        response = self.http.post(f"{self.base}{path}", json=body, **kwargs)
        if response.status_code >= 400:
            raise SystemExit(f"POST {path} -> {response.status_code}: {response.text[:500]}")
        return response.json()


def wait(api: Api, run_id: str, done, label: str, timeout_s: float) -> dict:
    started, seen = time.time(), {}
    while time.time() - started < timeout_s:
        status = api.get(f"/factory/{run_id}/status")
        for stage in status["stages"]:
            if seen.get(stage["key"]) != stage["status"]:
                seen[stage["key"]] = stage["status"]
                if stage["status"] != "pending":
                    log(f"  {stage['number']:02d} {stage['title']}: {stage['status']}"
                        + (f": {stage['summary']}" if stage.get("summary") and stage["status"] == "completed" else "")
                        + (f": {stage['error_message']}" if stage.get("error_message") else ""))
        if status["status"] == "failed" or done(status):
            log(f"{label}: run {status['status']} after {time.time() - started:.0f} s")
            return status
        time.sleep(POLL_SECONDS)
    raise SystemExit(f"Timed out after {timeout_s:.0f} s waiting for {label}.")


def all_events(api: Api, run_id: str) -> list[dict]:
    events, after = [], 0
    while True:
        page = api.get(f"/factory/{run_id}/events", after_id=after, limit=1000)
        events += page["items"]
        if len(page["items"]) < 1000:
            return events
        after = page["next_after_id"]


def export(api: Api, run_id: str, demo_dir: Path, runs_dir: Path) -> Path:
    out = demo_dir / "run"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(runs_dir / run_id, out / "artifacts")
    snapshots = out / "api"
    snapshots.mkdir(parents=True)

    def save(name: str, data) -> None:
        (snapshots / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    status = api.get(f"/factory/{run_id}/status")
    save("status.json", status)
    save("events.json", all_events(api, run_id))
    save("requirements.json", api.get(f"/factory/{run_id}/requirements"))
    save("groundability.json", api.get(f"/factory/{run_id}/groundability"))
    overview = api.get(f"/evaluations/{run_id}")
    save("evaluation_overview.json", overview)
    for summary in overview.get("iterations", []):
        save(f"evaluation_cases_iteration_{summary['iteration']}.json",
             api.get(f"/evaluations/{run_id}/cases", iteration=summary["iteration"]))
    save("optimization.json", api.get(f"/optimization/{run_id}"))
    if status.get("agent_id"):
        agent = api.get(f"/agents/{status['agent_id']}")
        save("agent.json", agent)
        for version in agent["versions"]:
            save(f"agent_definition_v{version['version']}.json",
                 api.get(f"/agents/{status['agent_id']}/definition", version=version["version"]))
    try:
        save("final_report.json", api.get(f"/reports/{run_id}"))
    except httpx.HTTPStatusError:
        log("No final report (stage 09 did not complete).")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("demo", help="demo folder name, e.g. hr_policy or ship_spares")
    parser.add_argument("--api", default="http://localhost:8000/api")
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR,
                        help="the backend's artifacts/runs directory (to export the run from)")
    parser.add_argument("--timeout-hours", type=float, default=4.0)
    args = parser.parse_args()

    demo_dir = DEMOS / args.demo
    config = json.loads((demo_dir / "demo.json").read_text(encoding="utf-8"))
    api = Api(args.api)
    health = api.http.get(f"{api.base}/health").json()
    if health.get("status") != "ok":
        raise SystemExit(f"Backend not ready: {json.dumps(health)[:500]}")

    document_ids = []
    for entry in config["documents"]:
        path = demo_dir / "documents" / entry["output"]
        uploaded = api.post("/documents/upload", files={"file": (path.name, path.read_bytes())})
        document_ids.append(uploaded["id"])
        log(f"uploaded {path.name} -> {uploaded['id']} ({uploaded['status']})")

    run = api.post("/factory/start", {"brief": config["brief"], "document_ids": document_ids, "title": config["name"]})
    run_id = run["id"]
    log(f"run {run_id} started")
    timeout = args.timeout_hours * 3600

    status = wait(api, run_id, lambda s: s["status"] != "created" and s["active_job"] is None, "interview", timeout)
    interview = api.get(f"/factory/{run_id}/interview")["interview"]
    answers = []
    for question in interview["questions"]:
        text = question["question"].lower()
        keyword = next((k["answer"] for k in config.get("keyword_answers", [])
                        if any(word in text for word in k["match"])), None)
        answer = keyword or config["interview_answers"].get(question["category"])
        log(f"Q [{question['category']}] {question['question']}")
        log(f"  -> {answer or '(skipped)'}")
        answers.append({"question_id": question["id"], "answer": answer} if answer
                       else {"question_id": question["id"], "skipped": True})
    api.post(f"/factory/{run_id}/answer", {"answers": answers})

    status = wait(api, run_id, lambda s: s["status"] == "awaiting_approval" and s["active_job"] is None,
                  "requirements", timeout)
    if status["status"] == "failed":
        export(api, run_id, demo_dir, args.runs_dir)
        return 1
    draft = api.get(f"/factory/{run_id}/requirements")["draft"]["requirements"]
    log("requirements draft:\n" + json.dumps(draft, indent=2))
    api.post(f"/factory/{run_id}/approve", {"requirements": draft})
    log("requirements approved unchanged; the pipeline is running")

    status = wait(api, run_id, lambda s: s["status"] in ("completed", "failed", "cancelled"), "pipeline", timeout)
    out = export(api, run_id, demo_dir, args.runs_dir)
    log(f"exported to {out.relative_to(REPO)} (run {status['status']}, {status['usage']['llm_calls']} LLM calls)")
    return 0 if status["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
