"""Task purpose and explicit capabilities replace built-in worker identities."""

import pytest
from pydantic import ValidationError

from zeekagent.builtin.agents import definitions
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.agents import AgentDefinition


def test_builtin_catalog_contains_only_main_modes():
    assert set(definitions()) == {"deepbuild", "ultrabuild"}


def test_implementation_contract_does_not_require_a_catalog_agent():
    value = AgentTaskContract.model_validate(
        {
            "title": "Implement pause",
            "purpose": "implementation",
            "task": "Implement pause without stale input.",
            "acceptance_criteria": ["Simulation stops while paused."],
            "writable_paths": ["src/pause.js"],
        }
    )
    assert value.purpose == "implementation"
    assert value.template_ref is None
    assert "agent" not in value.model_dump()


@pytest.mark.parametrize("purpose", ["analysis", "verification"])
def test_read_only_purpose_cannot_claim_source_files(purpose):
    with pytest.raises(ValidationError, match="read-only"):
        AgentTaskContract.model_validate(
            {
                "title": "developer",
                "purpose": purpose,
                "task": "Inspect pause behavior.",
                "acceptance_criteria": ["Return supported findings."],
                "writable_paths": ["src/pause.js"],
            }
        )


def test_retired_agent_selector_is_not_silently_accepted():
    with pytest.raises(ValidationError):
        AgentTaskContract.model_validate(
            {
                "agent": "developer",
                "task": "Implement pause.",
                "acceptance_criteria": ["Pause works."],
            }
        )


def test_custom_sub_template_cannot_enable_delegation():
    with pytest.raises(ValidationError, match="delegate"):
        AgentDefinition.model_validate(
            {
                "name": "custom-auditor",
                "type": "sub",
                "description": "Inspect authorization.",
                "system_prompt": "Inspect the supplied inputs.",
                "delegation": {"enabled": True},
            }
        )
