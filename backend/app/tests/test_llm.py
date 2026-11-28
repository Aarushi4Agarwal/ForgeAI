"""LLM client, prompt registry, structured generation and readiness checks."""

import json

import httpx
import pytest
from pydantic import BaseModel

from app.core.exceptions import BudgetExceededError, ExecutionError, LLMOutputError, LLMUnavailableError
from app.services.llm.ollama_client import OllamaClient, OllamaHealth
from app.services.llm.prompts import load_prompt, render_prompt
from app.services.llm.readiness import ensure_llm_ready
from app.services.llm.structured import StructuredGenerator
from app.services.llm.types import ChatMessage
from app.tests.fakes import ScriptedLLM

# --- Ollama chat over a mocked transport ---------------------------------------


def test_chat_sends_schema_and_options_and_parses_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"model": "qwen2.5:3b", "message": {"content": '{"a": 1}'},
                                         "prompt_eval_count": 40, "eval_count": 7})

    client = OllamaClient("http://ollama.test", transport=httpx.MockTransport(handler))
    response = client.chat([ChatMessage(role="user", content="hi")], model="qwen2.5:3b",
                           json_schema={"type": "object"}, options={"temperature": 0, "seed": 42})

    assert seen["format"] == {"type": "object"} and seen["stream"] is False
    assert seen["options"] == {"temperature": 0, "seed": 42}
    assert (response.content, response.prompt_tokens, response.completion_tokens) == ('{"a": 1}', 40, 7)


def test_chat_reports_missing_model_with_pull_command():
    client = OllamaClient("http://ollama.test", transport=httpx.MockTransport(lambda r: httpx.Response(404, json={})))
    with pytest.raises(LLMUnavailableError) as exc:
        client.chat([ChatMessage(role="user", content="hi")], model="qwen2.5:3b")
    assert exc.value.details["action"] == "Run `ollama pull qwen2.5:3b`."


def test_chat_reports_unreachable_runtime():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    client = OllamaClient("http://ollama.test", transport=httpx.MockTransport(refuse))
    with pytest.raises(LLMUnavailableError, match="Cannot reach Ollama"):
        client.chat([ChatMessage(role="user", content="hi")], model="m")


# --- prompts ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ["intake_prompt", "requirements_prompt"])
def test_committed_prompts_load_with_stable_versions(name):
    template = load_prompt(name)
    assert template.system and template.user
    assert len(template.version) == 12 and template.version == load_prompt(name).version


def test_render_substitutes_variables_and_keeps_json_braces():
    prompt = render_prompt("intake_prompt", brief="B", document_digest="D", document_count=2, max_questions=5)
    assert "at most 5 questions" in prompt.system
    assert '{"questions": [...]}' in prompt.user and "BRIEF:\nB" in prompt.user


def test_render_fails_loudly_on_missing_variables():
    with pytest.raises(ExecutionError, match="missing variable"):
        render_prompt("intake_prompt", brief="B")


# --- structured generation -------------------------------------------------------


class Answer(BaseModel):
    value: int


class Recorder:
    def __init__(self, limit: int = 100) -> None:
        self.records = []
        self.limit = limit

    def before_call(self) -> None:
        if len(self.records) >= self.limit:
            raise BudgetExceededError("budget")

    def record(self, record) -> None:
        self.records.append(record)


PROMPT = render_prompt("intake_prompt", brief="B", document_digest="D", document_count=1, max_questions=5)


def _generator(responses, recorder=None, retries=2):
    llm = ScriptedLLM({"intake interviewer": responses})
    return llm, StructuredGenerator(llm, model="m", recorder=recorder or Recorder(), max_retries=retries)


def test_valid_output_is_returned_and_recorded():
    recorder = Recorder()
    llm, generator = _generator([{"value": 3}], recorder)
    assert generator.generate(PROMPT, Answer) == Answer(value=3)
    assert [r.ok for r in recorder.records] == [True]
    assert recorder.records[0].prompt_version == PROMPT.version
    assert llm.calls[0]["json_schema"] == Answer.model_json_schema()
    assert llm.calls[0]["options"] == {"temperature": 0.2, "seed": 42, "num_ctx": 8192}


def test_invalid_output_is_retried_with_the_validation_error():
    recorder = Recorder()
    llm, generator = _generator(['{"value": "many"}', {"value": 4}], recorder)
    assert generator.generate(PROMPT, Answer) == Answer(value=4)
    assert [r.ok for r in recorder.records] == [False, True]
    retry_messages = llm.calls[1]["messages"]
    assert retry_messages[-2].content == '{"value": "many"}'          # model sees its own output
    assert "value" in retry_messages[-1].content                      # ...and the exact error


def test_persistently_invalid_output_raises_instead_of_defaulting():
    recorder = Recorder()
    _, generator = _generator(["not json", "{}", '{"value": null}'], recorder)
    with pytest.raises(LLMOutputError):
        generator.generate(PROMPT, Answer)
    assert len(recorder.records) == 3 and not any(r.ok for r in recorder.records)


def test_budget_is_checked_before_every_call():
    _, generator = _generator(["bad", "bad", "bad"], Recorder(limit=1))
    with pytest.raises(BudgetExceededError):
        generator.generate(PROMPT, Answer)


# --- readiness --------------------------------------------------------------------


@pytest.mark.parametrize("health,match", [
    (OllamaHealth(reachable=False, error="refused"), "not running"),
    (OllamaHealth(reachable=True, available_models=["llama3:latest"]), "has not been pulled"),
], ids=["down", "model-missing"])
def test_readiness_fails_fast_with_actionable_errors(health, match):
    with pytest.raises(LLMUnavailableError, match=match) as exc:
        ensure_llm_ready(ScriptedLLM(health=health), "qwen2.5:3b")
    assert "action" in exc.value.details


def test_readiness_passes_when_model_present():
    ensure_llm_ready(ScriptedLLM(), "qwen2.5:3b")


# --- semantic output checks (regression: real qwen2.5:3b output, 2026-11-28) ---------

from app.services.llm.output_checks import foreign_script_errors  # noqa: E402

OBSERVED = "Are they all on the same ship or across multiple ships? Why? (essential)\u064a\u0631\u0627\u0646\u06cc\u0647\u0148"


def test_foreign_script_is_flagged_relative_to_the_input():
    errors = foreign_script_errors([("q", OBSERVED)], reference="An English brief about HR policies.")
    assert len(errors) == 1 and "arabic" in errors[0]


@pytest.mark.parametrize("text", ["Müller's leave request", "Résumé of the café policy", "Plain ASCII"])
def test_accented_latin_is_allowed(text):
    assert foreign_script_errors([("q", text)], reference="English brief") == []


def test_scripts_present_in_the_input_are_allowed():
    assert foreign_script_errors([("q", "Политика отпусков")], reference="Бриф: политика") == []


def test_semantic_check_failures_are_retried_with_feedback():
    recorder = Recorder()
    llm, generator = _generator([{"value": 13}, {"value": 7}], recorder)
    result = generator.generate(PROMPT, Answer, check=lambda a: ["value: unlucky number"] if a.value == 13 else [])
    assert result.value == 7
    assert [r.ok for r in recorder.records] == [False, True]
    assert "unlucky number" in llm.calls[1]["messages"][-1].content


# --- regression: optional fields were never generated under constrained decoding ---------

from app.schemas.requirements import QuestionSetDraft, RequirementsDocument  # noqa: E402
from app.services.llm.structured import require_all_properties  # noqa: E402


def test_schema_sent_to_the_model_requires_every_field():
    original = RequirementsDocument.model_json_schema()
    assert "must_refuse_topics" not in original["required"]  # pydantic: has a default
    forced = require_all_properties(original)
    assert set(forced["required"]) == set(original["properties"])
    assert original["required"] != forced["required"]  # input not mutated


def test_nested_definitions_are_forced_too():
    forced = require_all_properties(QuestionSetDraft.model_json_schema())
    question = forced["$defs"]["QuestionDraft"]
    assert set(question["required"]) == {"question", "category", "why", "essential"}


def test_generator_sends_the_forced_schema():
    llm, generator = _generator([REQUIREMENTS_JSON])
    generator.generate(PROMPT, RequirementsDocument)
    assert "must_refuse_topics" in llm.calls[0]["json_schema"]["required"]


from app.tests.fakes import REQUIREMENTS_DOC as REQUIREMENTS_JSON  # noqa: E402
