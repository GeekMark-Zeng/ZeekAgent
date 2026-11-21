"""Versioned user decisions on one workspace agent's model and tool authority."""

from typing import Literal, NamedTuple, Self

from pydantic import ConfigDict, model_validator
from pydantic.json_schema import SkipJsonSchema

from zeekagent.domain.hyper_objectives import HyperEpochRequest, HyperExecutionPreferences
from zeekagent.domain.models import PositiveInt, ReasoningEffort, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.modules.contracts.api.permissions import PermissionLevel

ModelChangeMode = Literal["next_turn", "stop_then_restart"]


class ResolvedWorkItemModel(NamedTuple):
    provider: str
    model: str
    effort: ReasoningEffort | None


class HyperTaskSettingsPatch(HyperEpochRequest):
    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {"required": ["model_ref"]},
                {"required": ["reasoning_effort"]},
                {"required": ["permission_level"]},
            ],
            "allOf": [
                {
                    "if": {
                        "properties": {"apply_mode": {"const": "stop_then_restart"}},
                        "required": ["apply_mode"],
                    },
                    "then": {
                        "required": ["expected_run_id"],
                        "anyOf": [{"required": ["model_ref"]}, {"required": ["reasoning_effort"]}],
                    },
                }
            ],
        }
    )
    control_epoch: PositiveInt
    objective_control_epoch: PositiveInt
    expected_run_id: NonemptyString | None = None
    model_ref: NonemptyString | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel | SkipJsonSchema[None] = None
    apply_mode: ModelChangeMode = "next_turn"

    @model_validator(mode="after")
    def require_setting(self) -> Self:
        model_change = bool(self.model_fields_set & {"model_ref", "reasoning_effort"})
        if not model_change and "permission_level" not in self.model_fields_set:
            raise ValueError("Choose a work-item setting to change.")
        if "permission_level" in self.model_fields_set and self.permission_level is None:
            raise ValueError("Choose an explicit permission level.")
        if self.apply_mode == "stop_then_restart" and not model_change:
            raise ValueError("An immediate model change requires a model or reasoning setting.")
        if (
            self.apply_mode == "stop_then_restart"
            and "expected_run_id" not in self.model_fields_set
        ):
            raise ValueError(
                "Identify the execution shown when requesting an immediate model change."
            )
        return self


class HyperTaskSettingsReceipt(StrictModel):
    task_id: str
    objective_id: str
    settings_revision: PositiveInt
    requested_settings: HyperExecutionPreferences
    model_effect: Literal["next_turn", "pending_restart", "unchanged"]
    permission_effect: Literal["next_tool", "next_run", "unchanged"]
    run_id: str | None = None
