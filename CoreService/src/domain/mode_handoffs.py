"""Durable, safe-boundary requests to continue one development task in another mode."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString, Resource

BuildMode = Literal["ultrabuild", "deepbuild"]
SwitchStatus = Literal[
    "preparing",
    "draining",
    "waiting_processes",
    "waiting_input",
    "waiting_approval",
    "recovery_required",
    "completed",
    "failed",
]


class RunModeSwitch(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt
    target_mode: BuildMode


class ModeSwitch(Resource):
    source_run_id: NonemptyString
    source_generation: PositiveInt
    session_id: NonemptyString
    development_id: NonemptyString
    target_mode: BuildMode
    target_run_id: NonemptyString | None = None
    status: SwitchStatus = "preparing"
    pending_process_ids: list[str] = Field(default_factory=list)
    pending_input_ids: list[str] = Field(default_factory=list)
    pending_approval_ids: list[str] = Field(default_factory=list)
    reason: str | None = None
