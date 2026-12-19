"""The public agent has one execution policy without selectable development modes."""

import pytest
from pydantic import ValidationError

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
)
from zeekagent.adapters.storage.internal.persistence.tables import metadata
from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.developments import Development
from zeekagent.domain.resources import Session, SessionCreate, SessionPatch
from zeekagent.domain.runs import Run, RunConfiguration, TurnCreate, TurnRetry
from zeekagent.domain.session_starts import SessionFromMessage
from zeekagent.domain.settings import (
    ServiceSettings,
    SettingsPatch,
    WorkspaceConfigurationPatch,
)
from zeekagent.resources.agents import MODULE_PIPELINE_TOOLS, definitions


def test_only_main_agent_keeps_adaptive_delegation_and_module_delivery_tools():
    agents = definitions()
    assert set(agents) == {"zeekagent"}
    main = agents["zeekagent"]
    assert main.type == "main"
    assert main.delegation.enabled
    assert set(MODULE_PIPELINE_TOOLS) <= set(main.tools)
    assert {"start_agent_task", "run_validation", "write_file"} <= set(main.tools)
    assert "actual independent benefit" in main.system_prompt


@pytest.mark.parametrize(
    "schema, removed",
    [
        (AgentDefinition, {"collaboration_mode"}),
        (SessionCreate, {"mode"}),
        (SessionFromMessage, {"mode"}),
        (SessionPatch, {"mode"}),
        (Session, {"mode"}),
        (TurnCreate, {"mode"}),
        (TurnRetry, {"mode"}),
        (Run, {"mode", "handoff_source_run_id"}),
        (
            RunConfiguration,
            {"mode", "collaboration_mode", "handoff_context", "handoff_source_run_id"},
        ),
        (Development, {"mode"}),
        (ServiceSettings, {"default_agent"}),
        (SettingsPatch, {"default_agent"}),
        (WorkspaceConfigurationPatch, {"default_agent"}),
    ],
)
def test_mode_fields_are_removed_from_public_contracts(schema, removed):
    assert removed.isdisjoint(schema.model_json_schema()["properties"])


def test_retired_mode_setting_is_rejected_instead_of_ignored():
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        SettingsPatch.model_validate({"default_agent": "retired"})


def test_mode_storage_and_handoff_tables_are_removed():
    assert "default_agent" not in sessions.c
    assert "mode" not in development_executions.c
    assert not any("mode_handoff" in name for name in metadata.tables)
    assert "zeek_development_file_executors" not in metadata.tables


def test_execution_backend_remains_independent_of_agent_policy():
    session = SessionCreate(workspace_id=None, execution_mode="isolated")
    assert session.execution_mode == "isolated"
    configuration = RunConfiguration(
        model_ref=None,
        workspace_id=None,
        execution_mode="isolated",
        context_epoch=0,
        limits={},
    )
    assert configuration.task_scope_required
