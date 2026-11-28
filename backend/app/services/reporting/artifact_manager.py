"""Filesystem layout for per-run artifacts.

    artifacts/runs/{run_id}/
        input/brief.txt, input/documents/
        requirements/  groundability/  agent/  evaluations/
        optimization/  reports/  logs/execution.jsonl

Design notes:
* Each run is isolated in its own directory.
* Every path is resolved and checked to stay inside the run directory, and
  run IDs must match a strict pattern, so user-controlled values can never
  escape (no ``../`` traversal).
* Writes are atomic (temp file + ``os.replace``): a crash mid-write never
  leaves a half-written JSON artifact behind.
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.core.ids import is_valid_run_id

RUN_SUBDIRECTORIES = (
    "input/documents",
    "requirements",
    "groundability",
    "agent",
    "evaluations",
    "optimization",
    "reports",
    "logs",
)

EXECUTION_LOG = "logs/execution.jsonl"


def _to_jsonable(data: Any) -> Any:
    if isinstance(data, BaseModel):
        return data.model_dump(mode="json")
    if isinstance(data, list):
        return [_to_jsonable(item) for item in data]
    return data


class ArtifactManager:
    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = Path(runs_dir).resolve()

    # --- paths ------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        if not is_valid_run_id(run_id):
            raise ValidationFailedError(f"Invalid run id: {run_id!r}")
        return self.runs_dir / run_id

    def path(self, run_id: str, relative: str) -> Path:
        base = self.run_dir(run_id)
        target = (base / relative).resolve()
        if base != target and base not in target.parents:
            raise ValidationFailedError(f"Artifact path escapes run directory: {relative!r}")
        return target

    def initialize_run(self, run_id: str) -> Path:
        base = self.run_dir(run_id)
        for sub in RUN_SUBDIRECTORIES:
            (base / sub).mkdir(parents=True, exist_ok=True)
        return base

    def exists(self, run_id: str, relative: str) -> bool:
        return self.path(run_id, relative).is_file()

    # --- writes -----------------------------------------------------------

    def _atomic_write(self, target: Path, content: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def write_text(self, run_id: str, relative: str, content: str) -> str:
        self._atomic_write(self.path(run_id, relative), content)
        return relative

    def write_json(self, run_id: str, relative: str, data: Any) -> str:
        content = json.dumps(_to_jsonable(data), indent=2, ensure_ascii=False, default=str)
        self._atomic_write(self.path(run_id, relative), content + "\n")
        return relative

    def append_jsonl(self, run_id: str, relative: str, record: dict[str, Any]) -> None:
        target = self.path(run_id, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    # --- reads ------------------------------------------------------------

    def read_text(self, run_id: str, relative: str) -> str:
        target = self.path(run_id, relative)
        if not target.is_file():
            raise NotFoundError(f"Artifact '{relative}' not found for run '{run_id}'.")
        return target.read_text(encoding="utf-8")

    def read_json(self, run_id: str, relative: str) -> Any:
        return json.loads(self.read_text(run_id, relative))

    def read_jsonl(self, run_id: str, relative: str) -> list[dict[str, Any]]:
        text = self.read_text(run_id, relative)
        return [json.loads(line) for line in text.splitlines() if line.strip()]
