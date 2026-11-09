"""A model-authored interpretation changes task intent, never execution authority."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.artifacts import MAX_TASK_ARTIFACT_INPUTS
from zeekagent.domain.models import StrictModel
from zeekagent.domain.pipeline import IntentDecision

Text = Annotated[str, Field(min_length=1, max_length=8192)]


class SteeringAssessment(StrictModel):
    reply: Text = Field(
        description="A brief natural reply in the user's language explaining "
        "what this guidance changes and the next action. No receipt template or "
        "claim that unperformed work is done."
    )
    change: Literal["response_only", "adjustment", "replacement"]
    objective: Text = Field(
        description="The complete current objective, preserving unaffected "
        "requirements and honoring explicit replacements."
    )
    acceptance_criteria: list[Text] = Field(min_length=1, max_length=64)
    superseded_decisions: list[Text] = Field(max_length=64)
    affected_task_ids: list[str] = Field(
        max_length=256,
        description="Existing tasks whose "
        "assignment or accepted result is no longer sufficient. "
        "The service also invalidates their dependents.",
    )
    finish_evidence: str = Field(
        default="",
        max_length=8192,
        exclude_if=lambda value: not value,
        description="Leave empty unless the latest pending USER guidance explicitly ends further "
        "work and asks for the current result with any unfinished checks disclosed. Copy its "
        "exact task-ending statement, not a quotation, condition, earlier input or assistant text. "
        "A status question or request for explanation alone does not end the task. Ending never "
        "turns failed or unverified work into a pass.",
    )

    @model_validator(mode="after")
    def consistent_change(self) -> Self:
        if self.change == "response_only" and (self.affected_task_ids or self.superseded_decisions):
            raise ValueError("A response-only change cannot invalidate work or decisions.")
        if len(set(self.affected_task_ids)) != len(self.affected_task_ids):
            raise ValueError("Affected task IDs must be unique.")
        if self.finish_evidence and not self.finish_evidence.strip():
            raise ValueError("Task-ending evidence cannot be whitespace.")
        return self


class SteeringState(StrictModel):
    run_id: str
    sequence: int
    input_ids: list[str]
    assessment: SteeringAssessment
    intent: IntentDecision
    message_id: str


class TaskContractUpdate(StrictModel):
    task: Text
    acceptance_criteria: list[Text] = Field(min_length=1, max_length=64)
    non_goals: list[Text] = Field(max_length=64)
    input_artifact_ids: list[str] = Field(
        default_factory=list,
        max_length=MAX_TASK_ARTIFACT_INPUTS,
        description="Replace explicit artifact inputs only when supplied. The parent must be "
        "authorized to read each artifact; omitted inputs retain the existing grant.",
    )
