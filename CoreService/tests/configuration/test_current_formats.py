"""Public configuration inputs accept only the current application formats."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.context_compression import ContextSettings, read_context_settings
from zeekagent.domain.file_tools import BatchedEditFileInput
from zeekagent.domain.models import Limits
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.settings import SettingsPatch


@pytest.mark.parametrize(
    "model,payload",
    [
        (ContextSettings, {"recent_turns": 20}),
        (ContextSettings, {"fact_boundary_turns": 50}),
        (SettingsPatch, {"context": {"recent_turns": 20}}),
        (Limits, {"build_subagents_per_run": 2}),
        (Limits, {"upgrade_backups": 5}),
        (SettingsPatch, {"permissions": {"max_level": "full"}}),
        (
            ModelProfile,
            {
                "name": "test",
                "max_input_tokens": 4096,
                "max_output_tokens": 512,
                "vision": False,
                "tool_calling": True,
                "structured_output": True,
            },
        ),
        (
            RunConfiguration,
            {
                "model_ref": None,
                "execution_mode": "trusted_local",
                "workspace_id": None,
                "context_epoch": 0,
                "limits": {},
                "file_tool_version": 41,
            },
        ),
        (
            BatchedEditFileInput,
            {
                "path": "app.py",
                "expected_digest": "sha256:" + "a" * 64,
                "old_text": "before",
                "new_text": "after",
            },
        ),
    ],
)
def test_retired_input_fields_are_rejected_instead_of_silently_converted(model, payload):
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_old_checkpoint_policy_is_read_without_retired_public_fields():
    policy = read_context_settings(
        {"recent_turns": 20, "fact_boundary_turns": 50, "automatic_compression": False}
    )
    assert not policy.automatic_compression
    assert "recent_turns" not in policy.model_dump()
    assert "fact_boundary_turns" not in policy.model_dump()
    with pytest.raises(ValidationError):
        read_context_settings({"unknown_context_setting": True})
