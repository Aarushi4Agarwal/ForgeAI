"""Per-run artifact storage: layout, safety and atomic writes."""

import pytest
from pydantic import BaseModel

from app.core.exceptions import NotFoundError, ValidationFailedError

RUN_ID = "run_20260101_120000_abcdef"


class Sample(BaseModel):
    name: str
    score: float


@pytest.mark.parametrize("bad_id", ["../etc", "run_1", "RUN_20260101_120000_abcdef", ""])
def test_invalid_run_ids_are_rejected(artifacts, bad_id):
    with pytest.raises(ValidationFailedError):
        artifacts.run_dir(bad_id)


@pytest.mark.parametrize("relative", ["../other/x.json", "../../secrets.txt", "agent/../../x"])
def test_paths_cannot_escape_the_run_directory(artifacts, relative):
    with pytest.raises(ValidationFailedError):
        artifacts.path(RUN_ID, relative)


def test_json_round_trip_with_pydantic_models(artifacts):
    artifacts.initialize_run(RUN_ID)
    artifacts.write_json(RUN_ID, "agent/agent_definition.json", Sample(name="hr", score=0.8))
    assert artifacts.read_json(RUN_ID, "agent/agent_definition.json") == {"name": "hr", "score": 0.8}


def test_atomic_write_leaves_no_temporary_files(artifacts):
    artifacts.write_json(RUN_ID, "reports/scorecard.json", {"a": 1})
    artifacts.write_json(RUN_ID, "reports/scorecard.json", {"a": 2})
    files = [p.name for p in artifacts.path(RUN_ID, "reports").iterdir()]
    assert files == ["scorecard.json"]
    assert artifacts.read_json(RUN_ID, "reports/scorecard.json") == {"a": 2}


def test_jsonl_appends_records_in_order(artifacts):
    for i in range(3):
        artifacts.append_jsonl(RUN_ID, "logs/execution.jsonl", {"i": i})
    assert [r["i"] for r in artifacts.read_jsonl(RUN_ID, "logs/execution.jsonl")] == [0, 1, 2]


def test_reading_a_missing_artifact_raises_not_found(artifacts):
    with pytest.raises(NotFoundError):
        artifacts.read_json(RUN_ID, "reports/final_report.json")
