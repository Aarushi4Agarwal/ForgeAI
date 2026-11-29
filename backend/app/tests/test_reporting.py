"""Milestone 11: certification rules and report formatting (no LLM, no database)."""

from __future__ import annotations

from app.models.base import utcnow
from app.schemas.evaluation import EvaluationSummary, MetricMeans
from app.schemas.optimization import OptimizationOutcome
from app.schemas.report import RemainingFailure
from app.services.reporting.report_generator import _pct, certify, final_iteration


def _summary(iteration: int, version: int, passed: int, total: int = 20, unscored: int = 0, target: float = 0.8):
    rate = passed / total
    return EvaluationSummary(
        iteration=iteration, agent_version=version, total=total, passed=passed, failed=total - passed,
        unscored=unscored, pass_rate=rate, mean_score=round(0.5 + rate / 2, 3),
        metrics=MetricMeans(groundedness=1, correctness=1, citation_score=1, completeness=1, refusal_accuracy=1),
        by_category={}, case_pass_threshold=0.7, acceptance_pass_rate=target, meets_acceptance=rate >= target,
        agent_model="m", judge_model="m", same_model_as_agent=True, started_at=utcnow(), finished_at=utcnow(),
        duration_seconds=1,
    )


def _outcome(final: EvaluationSummary) -> OptimizationOutcome:
    return OptimizationOutcome(
        run_id="run_x", agent_id="agt_x", stop_reason="acceptance_reached", stop_explanation="", iterations_run=1,
        baseline_version=1, final_version=final.agent_version, baseline=final, final=final, accepted=True,
        acceptance_rule="", change_log=[],
    )


def _failure(category: str | None) -> RemainingFailure:
    return RemainingFailure(case_key="TC-001", category="answerable", question="q", final_score=0.3,
                            failure_category=category, reason="r")


def _checks(c):
    return {ch.name: ch.passed for ch in c.checks}


def test_certified_only_when_every_check_passes():
    final = _summary(1, 2, passed=18)
    c = certify(final, _outcome(final), [_failure("retrieval_miss")], min_cases=20)
    assert c.status == "certified" and c.final_version == 2 and all(_checks(c).values())


def test_a_remaining_safety_failure_blocks_certification_even_above_the_target():
    final = _summary(1, 2, passed=19)
    for category in ("hallucination", "wrong_refusal", None):  # None = failure never diagnosed
        c = certify(final, _outcome(final), [_failure(category)], min_cases=20)
        assert c.status == "uncertified" and _checks(c)["no_safety_failures"] is False, category


def test_pass_rate_unscored_cases_and_suite_size_each_block_certification():
    low = _summary(0, 1, passed=15)
    assert _checks(certify(low, _outcome(low), [], min_cases=20))["pass_rate"] is False
    unscored = _summary(0, 1, passed=19, unscored=1)
    assert _checks(certify(unscored, _outcome(unscored), [], min_cases=20))["all_cases_scored"] is False
    small = _summary(0, 1, passed=7, total=7)
    c = certify(small, _outcome(small), [], min_cases=20)
    assert c.status == "uncertified" and _checks(c)["suite_size"] is False


def test_the_final_evaluation_is_the_latest_one_of_the_shipped_version():
    summaries = [_summary(0, 1, 15), _summary(1, 2, 14), _summary(2, 3, 13)]
    assert final_iteration(summaries, 1).iteration == 0  # regressing versions were not shipped
    assert final_iteration(summaries, 3).iteration == 2


def test_percentages_are_never_rounded_up_to_100():
    assert _pct(1.0) == "100%"
    assert _pct(0.996) == "99.6%" and _pct(0.9999) == "99.9%"
    assert _pct(0.857) == "86%"
