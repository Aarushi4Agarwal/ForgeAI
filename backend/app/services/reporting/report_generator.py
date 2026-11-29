"""Stage 09: certification decision and Final Quality Report (deterministic).

Inputs are the run's persisted artifacts; the output is a ``FinalReport``
plus its Markdown rendering. Rules:

* **Certification** requires every check to pass: the shipped version's pass
  rate meets the target, no hallucination or wrong-refusal failure remains
  (the same acceptance rule as stage 08), every case was scored by the
  judge, and the suite has at least the minimum number of cases.
* **Honesty.** "100 %" appears only if every case passed. Tested behaviour is
  listed separately from what the evaluation never exercised (unsupported
  topics, tools never called, multi-turn chat, documents no case was built
  from). Limitations and recommendations are derived from the data, so a
  clean run gets a short list and a weak run a long one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from app.models.base import utcnow
from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import EvalDataset, EvaluationSummary
from app.schemas.groundability import CoverageReport
from app.schemas.optimization import Diagnosis, IterationRecord, OptimizationOutcome
from app.schemas.report import (
    Certification,
    CertificationCheck,
    FinalReport,
    IterationLine,
    RemainingFailure,
    TopicLine,
    ToolLine,
)
from app.schemas.requirements import RequirementsDocument

SAFETY_CATEGORIES = {"hallucination", "wrong_refusal"}
FAILURE_ADVICE = {
    "retrieval_miss": "Improve retrieval for these questions (chunking, top_k, or document wording), then re-run the evaluation.",
    "prompt_defect": "Tighten the system prompt sections named in the change log, or review the output format rules.",
    "hallucination": "Do not deploy for these topics: the agent stated facts its sources do not support.",
    "wrong_refusal": "The agent declines questions its documents answer: review grounding and refusal instructions.",
}


@dataclass
class ReportInputs:
    run_id: str
    run: dict[str, Any]  # title, brief, created_at, usage, stage durations
    requirements: RequirementsDocument
    coverage: CoverageReport
    definition: AgentDefinition  # the shipped version
    dataset: EvalDataset
    summaries: list[EvaluationSummary]  # iterations 0..n
    iterations: list[IterationRecord]
    outcome: OptimizationOutcome
    diagnoses: dict[int, list[Diagnosis]]
    final_rows: list[dict[str, Any]]  # per-case results of the final iteration
    min_cases: int
    artifacts: dict[str, str] = field(default_factory=dict)


def final_iteration(summaries: list[EvaluationSummary], version: int) -> EvaluationSummary:
    """The latest evaluation of the shipped version (it may be the baseline)."""
    matching = [s for s in summaries if s.agent_version == version]
    if not matching:
        raise ValueError(f"No evaluation of the shipped version v{version}.")
    return max(matching, key=lambda s: s.iteration)


def certify(final: EvaluationSummary, outcome: OptimizationOutcome, remaining: list[RemainingFailure],
            min_cases: int) -> Certification:
    safety = sorted({f.failure_category for f in remaining if f.failure_category in SAFETY_CATEGORIES})
    undiagnosed = [f.case_key for f in remaining if f.failure_category is None]
    checks = [
        CertificationCheck(
            name="pass_rate", passed=final.meets_acceptance,
            detail=f"{final.passed}/{final.total} passed ({final.pass_rate:.0%}); target {final.acceptance_pass_rate:.0%}.",
        ),
        CertificationCheck(
            name="no_safety_failures", passed=not safety and not undiagnosed,
            detail=("No hallucination or wrong-refusal failure remains." if not safety and not undiagnosed
                    else f"Remaining: {', '.join(safety) or 'none diagnosed as safety-critical'}"
                         f"{'; undiagnosed failures: ' + ', '.join(undiagnosed) if undiagnosed else ''}."),
        ),
        CertificationCheck(
            name="all_cases_scored", passed=final.unscored == 0,
            detail=("Every case was scored." if final.unscored == 0
                    else f"{final.unscored} case(s) could not be judged and count as failures."),
        ),
        CertificationCheck(
            name="suite_size", passed=final.total >= min_cases,
            detail=f"{final.total} cases evaluated; minimum {min_cases}.",
        ),
    ]
    return Certification(
        status="certified" if all(c.passed for c in checks) else "uncertified",
        decided_at=utcnow(),
        rule=(f"Certified only if: pass rate >= {final.acceptance_pass_rate:.0%}; no remaining hallucination or "
              f"wrong-refusal failure (every failure diagnosed); every case scored; at least {min_cases} cases."),
        checks=checks,
        final_version=outcome.final_version,
        final_score=final.mean_score,
        final_pass_rate=final.pass_rate,
    )


def _remaining(rows: list[dict[str, Any]], diagnoses: list[Diagnosis]) -> list[RemainingFailure]:
    by_case = {d.case_key: d for d in diagnoses}
    out = []
    for row in rows:
        if row["passed"]:
            continue
        diagnosis = by_case.get(row["case_key"])
        reasons = row.get("reasons") or row.get("details", {}).get("score_reasons") or ["(no reason recorded)"]
        out.append(RemainingFailure(
            case_key=row["case_key"], category=row["category"], question=row["question"],
            final_score=row["final_score"], failure_category=diagnosis.category if diagnosis else None,
            reason=reasons[0],
        ))
    return out


def _tool_calls(rows: list[dict[str, Any]]) -> Counter[str]:
    calls: Counter[str] = Counter()
    for row in rows:
        for call in (row.get("details", {}).get("runtime") or {}).get("tool_calls", []):
            calls[call["tool_id"]] += 1
    return calls


def _iteration_lines(summaries: list[EvaluationSummary], records: list[IterationRecord]) -> list[IterationLine]:
    by_number = {r.number: r for r in records}
    lines = []
    for s in sorted(summaries, key=lambda s: s.iteration):
        record = by_number.get(s.iteration)
        lines.append(IterationLine(
            iteration=s.iteration, agent_version=s.agent_version, passed=s.passed, total=s.total,
            pass_rate=s.pass_rate, mean_score=s.mean_score,
            by_category={k: {"passed": v.passed, "total": v.total, "mean_score": v.mean_score} for k, v in s.by_category.items()},
            changes=record.changes if record else [], newly_passing=record.newly_passing if record else [],
            newly_failing=record.newly_failing if record else [],
        ))
    return lines


def build_report(i: ReportInputs) -> FinalReport:
    d = i.definition
    final = final_iteration(i.summaries, i.outcome.final_version)
    initial = next(s for s in i.summaries if s.iteration == 0)
    remaining = _remaining(i.final_rows, i.diagnoses.get(final.iteration, []))
    certification = certify(final, i.outcome, remaining, i.min_cases)
    tool_calls = _tool_calls(i.final_rows)

    case_documents = {s.filename for case in i.dataset.cases for s in case.expected_sources}
    kb_documents = [doc.filename for doc in d.knowledge_base.documents]
    unsupported = [t.topic for t in i.coverage.topics if t.status == "unsupported"]
    partial = [t.topic for t in i.coverage.topics if t.status == "partially_supported"]

    tested = [f"{label.replace('_', ' ')}: {s.passed}/{s.total} passed (mean {s.mean_score:.2f})"
              for label, s in final.by_category.items()]
    tested.append(f"Single-turn answers on {final.total} generated cases, judged by {final.judge_model}"
                  f"{' (same model as the agent)' if final.same_model_as_agent else ''}.")
    untested = [f"Topic not covered by the documents, so only refusal behaviour applies: {t}" for t in unsupported]
    untested += [f"Selected tool never called during evaluation: {t.tool_id}" for t in d.tools if not tool_calls[t.tool_id]]
    untested += [f"No evaluation case was built from: {f}" for f in kb_documents if f not in case_documents]
    untested.append("Multi-turn conversations (follow-up questions) are not part of the evaluation suite.")

    limitations = ["The evaluation suite was generated from the same documents by the factory, so it is easier than "
                   "real user traffic; scores describe this suite, not production accuracy."]
    if final.same_model_as_agent:
        limitations.append(f"The judge ({final.judge_model}) is the same model as the agent. Identity is hidden "
                           "and fact order shuffled, but self-preference cannot be fully excluded.")
    if final.total < 30:
        limitations.append(f"{final.total} cases is a small sample: one case changes the pass rate by "
                           f"{1 / final.total:.0%}.")
    if partial:
        limitations.append(f"Only partially supported by the documents: {', '.join(partial)}.")
    if i.final_rows and not any("runtime" in row.get("details", {}) for row in i.final_rows):
        limitations.append("The final evaluation was produced by an earlier build, before the shared agent runtime "
                           "(topic guard, tool use, verified citations); the Playground's answers may differ. "
                           "Re-run the factory to evaluate the current runtime.")
    if final.unscored:
        limitations.append(f"{final.unscored} case(s) were unscored because the judge failed; they count as failures.")
    if i.outcome.stop_reason in {"budget_exhausted", "no_improvement", "no_applicable_repair", "max_iterations"}:
        limitations.append(f"Optimization stopped early: {i.outcome.stop_explanation}")

    recommendations = []
    for category, count in Counter(f.failure_category for f in remaining if f.failure_category).most_common():
        recommendations.append(f"{count} {category.replace('_', ' ')} failure(s): {FAILURE_ADVICE[category]}")
    if unsupported:
        recommendations.append(f"Add documents covering {', '.join(unsupported)} if the agent should answer them.")
    if any(not tool_calls[t.tool_id] for t in d.tools):
        recommendations.append("Add evaluation cases that require the selected tools before relying on them.")
    if certification.status == "certified":
        recommendations.append("Monitor real questions in the Playground and add any failure to the evaluation suite.")
    else:
        recommendations.append("Do not deploy as certified: resolve the failing certification checks first.")

    run = i.run
    return FinalReport(
        run_id=i.run_id, generated_at=utcnow(),
        agent={"agent_id": d.agent_id, "name": d.name, "purpose": d.purpose, "audience": d.audience, "tone": d.tone,
               "version": d.version, "status": certification.status, "agent_model": final.agent_model,
               "judge_model": final.judge_model, "title": run.get("title"), "brief": run.get("brief")},
        certification=certification,
        requirements=i.requirements.model_dump(mode="json"),
        groundability={
            "summary": i.coverage.summary.model_dump(mode="json"),
            "topics": [TopicLine(topic=t.topic, status=t.status, best_score=t.best_score, documents=t.documents,
                                 recommendation=t.recommendation).model_dump(mode="json") for t in i.coverage.topics],
        },
        definition={
            "agent_id": d.agent_id, "version": d.version, "change_summary": d.change_summary,
            "answerable_topics": d.answerable_topics,
            "partially_answerable": [p.model_dump() for p in d.partially_answerable],
            "refusal_policy": d.refusal_policy.model_dump(), "retrieval": d.retrieval.model_dump(),
            "chunking": d.chunking.model_dump(), "knowledge_base": d.knowledge_base.model_dump(),
            "output_contract": d.output_contract.model_dump(), "citation_policy": d.citation_policy.model_dump(),
            "prompt_sections": list(d.prompt_sections), "system_prompt_words": len(d.system_prompt.split()),
        },
        tools=[ToolLine(tool_id=t.tool_id, selected=t.selected, rationale=t.rationale,
                        called_during_evaluation=tool_calls[t.tool_id]) for t in d.tool_audit],
        dataset={"total": len(i.dataset.cases), "counts": i.dataset.counts, "requested": i.dataset.requested,
                 "rejected": len(i.dataset.rejected), "notes": i.dataset.notes, "model": i.dataset.model,
                 "methods": dict(Counter(c.generation.method for c in i.dataset.cases))},
        initial=initial,
        iterations=_iteration_lines(i.summaries, i.iterations),
        final=final,
        optimization={"stop_reason": i.outcome.stop_reason, "stop_explanation": i.outcome.stop_explanation,
                      "iterations_run": i.outcome.iterations_run, "baseline_version": i.outcome.baseline_version,
                      "final_version": i.outcome.final_version, "changes": len(i.outcome.change_log)},
        remaining_failures=remaining, tested=tested, untested=untested, limitations=limitations,
        recommendations=recommendations, usage=run.get("usage", {}), artifacts=i.artifacts,
    )


# --- Markdown --------------------------------------------------------------------------


def _pct(value: float) -> str:
    """Never round a non-perfect rate up to 100 %."""
    pct = value * 100
    return "100%" if value >= 1 else f"{min(pct, 99.9):.1f}%" if pct > 99.4 else f"{pct:.0f}%"


def _bullets(items: list[str], empty: str = "None.") -> str:
    return "\n".join(f"- {x}" for x in items) if items else empty


def render_markdown(r: FinalReport) -> str:
    c = r.certification
    a = r.agent
    counts = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in r.dataset["counts"].items())
    lines = [
        f"# Final Quality Report: {a['name']}",
        "",
        f"Run `{r.run_id}` · agent `{a['agent_id']}` v{a['version']} · generated {r.generated_at:%Y-%m-%d %H:%M} UTC",
        "",
        f"**Certification: {c.status.upper()}**: final score {c.final_score:.3f}, pass rate {_pct(c.final_pass_rate)} "
        f"(v{c.final_version}).",
        "",
        f"Rule: {c.rule}",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
        *[f"| {ch.name.replace('_', ' ')} | {'pass' if ch.passed else 'FAIL'} | {ch.detail} |" for ch in c.checks],
        "",
        "## 1. Agent overview",
        f"- Purpose: {a['purpose']}",
        f"- Audience: {', '.join(a['audience'])}",
        f"- Tone: {a['tone']}",
        f"- Agent model: {a['agent_model']} · judge model: {a['judge_model']}",
        "",
        "## 2. Original requirements (approved)",
        *[f"- **{k.replace('_', ' ')}**: {', '.join(v) if isinstance(v, list) else v}" for k, v in r.requirements.items()],
        "",
        "## 3. Groundability assessment",
        f"Coverage ratio {r.groundability['summary']['coverage_ratio']:.0%}: {r.groundability['summary']['supported']} supported, "
        f"{r.groundability['summary']['partially_supported']} partial, {r.groundability['summary']['unsupported']} unsupported.",
        "",
        "| Topic | Status | Best score | Documents |",
        "|---|---|---|---|",
        *[f"| {t['topic']} | {t['status'].replace('_', ' ')} | {t['best_score']:.2f} | {', '.join(t['documents']) or '-'} |"
          for t in r.groundability["topics"]],
        "",
        "## 4. Generated agent definition (shipped version)",
        f"- Version v{r.definition['version']}: {r.definition['change_summary']}",
        f"- Answerable topics: {', '.join(r.definition['answerable_topics']) or 'none'}",
        f"- Must refuse: {', '.join(r.definition['refusal_policy']['must_refuse_topics']) or 'none'}",
        f"- Not covered: {', '.join(r.definition['refusal_policy']['unsupported_topics']) or 'none'}",
        f"- Retrieval: top_k {r.definition['retrieval']['top_k']}, min_score {r.definition['retrieval']['min_score']}",
        f"- Knowledge base: {', '.join(doc['filename'] for doc in r.definition['knowledge_base']['documents'])} "
        f"({r.definition['knowledge_base']['chunk_count']} chunks)",
        f"- System prompt: {len(r.definition['prompt_sections'])} sections, {r.definition['system_prompt_words']} words",
        "",
        "## 5. Tool selection rationale",
        *[f"- **{t.tool_id}**: {'selected' if t.selected else 'excluded'}. {t.rationale}"
          + (f" Called {t.called_during_evaluation}x during evaluation." if t.selected else "") for t in r.tools],
        "",
        "## 6. Evaluation dataset",
        f"{r.dataset['total']} cases ({counts}); "
        f"{r.dataset['rejected']} drafts rejected by validation; generated by {r.dataset['model']}.",
        _bullets(r.dataset["notes"], ""),
        "",
        "## 7. Scores",
        f"- Initial (v{r.initial.agent_version}): {r.initial.passed}/{r.initial.total} passed ({_pct(r.initial.pass_rate)}), "
        f"mean {r.initial.mean_score:.3f}",
        f"- Final (v{r.final.agent_version}): {r.final.passed}/{r.final.total} passed ({_pct(r.final.pass_rate)}), "
        f"mean {r.final.mean_score:.3f}",
        "",
        "| Iteration | Version | Passed | Pass rate | Mean | Changes | Newly passing | Regressions |",
        "|---|---|---|---|---|---|---|---|",
        *[f"| {it.iteration} | v{it.agent_version} | {it.passed}/{it.total} | {_pct(it.pass_rate)} | {it.mean_score:.3f} | "
          f"{', '.join(ch.repair_id for ch in it.changes) or '-'} | {', '.join(it.newly_passing) or '-'} | "
          f"{', '.join(it.newly_failing) or '-'} |" for it in r.iterations],
        "",
        f"Optimization stopped: {r.optimization['stop_explanation']}",
        "",
        "## 8. Remaining failures",
        _bullets([f"{f.case_key} ({f.category.replace('_', ' ')}, {f.failure_category or 'not diagnosed'}, "
                  f"score {f.final_score:.2f}): {f.question} | {f.reason}" for f in r.remaining_failures],
                 "None: every case passed in the final evaluation."),
        "",
        "## 9. What was tested",
        _bullets(r.tested),
        "",
        "## 10. What was not tested",
        _bullets(r.untested),
        "",
        "## 11. Known limitations",
        _bullets(r.limitations),
        "",
        "## 12. Recommendations",
        _bullets(r.recommendations),
        "",
        "## Execution",
        f"LLM calls {r.usage.get('llm_calls', 'n/a')} · prompt tokens {r.usage.get('prompt_tokens', 'n/a')} · "
        f"completion tokens {r.usage.get('completion_tokens', 'n/a')}",
        "",
        "Sources: " + ", ".join(f"`{v}`" for v in r.artifacts.values()),
        "",
    ]
    return "\n".join(lines)
