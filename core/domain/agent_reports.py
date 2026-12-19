"""Task evidence and its human presentation have separate completion responsibilities."""

from typing import Any

from pydantic import Field, JsonValue, field_validator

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

    @field_validator("user_answer", mode="before")
    @classmethod
    def readable_answer(cls, value: Any) -> str | None:
        # Persisted evidence remains valid when an older or noncompliant model omits
        # presentation. New completions request it; the result publisher supplies facts.
        return value.strip() if isinstance(value, str) and value.strip() else None


class AnalysisReport(AgentReport):
    summary: str = Field(min_length=1, pattern=r"\S")


def require_completion_answer(schema: dict[str, Any]) -> None:
    """Tighten the model-facing contract without invalidating saved factual reports."""
    field = schema["properties"]["user_answer"]
    schema["properties"]["user_answer"] = {
        "type": "string",
        "minLength": 1,
        "pattern": r"\S",
        "description": field["description"],
    }
    if "user_answer" not in schema.setdefault("required", []):
        schema["required"].append("user_answer")


def analysis_report(content: str) -> dict[str, JsonValue] | None:
    """Preserve ordinary analysis prose as a supported handoff without another generation."""
    try:
        report = AnalysisReport.model_validate_json(content)
    except ValueError:
        if not content.strip() or content.lstrip().startswith(("{", "[", "```")):
            return None
        report = AnalysisReport(summary=content, user_answer=content)
    return report.model_dump(mode="json")


RECORDED_RESULT_TEXT = {
    "ready": "The assigned work was delivered for review. Overall acceptance is still separate.",
    "passed": "This check reported a pass. Overall acceptance is decided by "
    "the verification process.",
    "failed": "This task reported issues that still need attention.",
    "blocked": "This task remains blocked. Required evidence or prerequisites are still missing.",
    "skipped": "This check was skipped; it does not establish a passing result.",
}
UNKNOWN_RESULT_TEXT = "This task returned a report without a verification verdict."
