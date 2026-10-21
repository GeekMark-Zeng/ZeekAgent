"""Optional human presentation alongside authoritative task report fields."""

from pydantic import Field, JsonValue

from zeekagent.domain.models import StrictModel


class AgentReport(StrictModel):
    user_answer: str | None = Field(
        default=None,
        exclude_if=lambda value: not value,
        description="A brief natural answer for the user, in their conversational language. "
        "Explain this assignment's result and concrete remaining limitation in a few sentences; "
        "do not claim overall delivery. Keep machine identifiers, receipt inventories and detailed "
        "findings in the other report fields. This answer is presentation, "
        "never acceptance evidence.",
    )


class AnalysisReport(AgentReport):
    summary: str = Field(min_length=1)


def analysis_report(content: str) -> dict[str, JsonValue] | None:
    """Recognize optional presentation without making analysis depend on JSON formatting."""
    try:
        report = AnalysisReport.model_validate_json(content)
    except ValueError:
        return None
    return report.model_dump(mode="json") if report.user_answer else None
