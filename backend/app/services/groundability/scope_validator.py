"""Turn a coverage report into the grounded scope the agent generator must obey.

This is where "unsupported topics must not silently enter the agent's
answerable scope" is enforced: only supported and partially supported topics
become answerable, and every non-supported topic becomes an explicit
restriction in the agent's instructions.
"""

from app.schemas.groundability import CoverageReport, GroundedScope, PartialTopic
from app.schemas.requirements import RequirementsDocument


def build_grounded_scope(requirements: RequirementsDocument, report: CoverageReport) -> GroundedScope:
    answerable = [t.topic for t in report.topics if t.status == "supported"]
    partial = [
        PartialTopic(
            topic=t.topic,
            caveat=(
                "Answer only what the documents state"
                + (f"; they do not cover: {', '.join(t.missing_aspects)}" if t.missing_aspects else "")
                + "."
            ),
        )
        for t in report.topics
        if t.status == "partially_supported"
    ]
    unsupported = [t.topic for t in report.topics if t.status == "unsupported"]

    restrictions = [*requirements.groundability_constraints]
    restrictions += [
        f"The documents do not cover '{topic}'. If asked about it, say the available documents do not cover it "
        "and do not answer from general knowledge."
        for topic in unsupported
    ]
    restrictions += [f"For '{p.topic}': {p.caveat}" for p in partial]
    return GroundedScope(
        answerable_topics=answerable,
        partially_answerable=partial,
        unsupported_topics=unsupported,
        restrictions=restrictions,
    )
