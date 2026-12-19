"""Agent parsing preserves explicit values and same-name builtin inheritance."""

import pytest

from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    parse_agent,
    resolve_definition,
)
from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.errors import ServiceError
from zeekagent.resources.agents import definitions


def test_builtin_catalog_has_one_main_agent_and_generic_delegation():
    values = definitions()
    assert set(values) == {"zeekagent"}
    for value in values.values():
        assert value.type == "main" and value.delegation.enabled
        assert value.delegation.template_refs == []
        assert {
            "start_agent_task",
            "get_agent_tasks",
            "wait_agent_tasks",
            "reply_agent_task",
            "cancel_agent_task",
        } <= set(value.tools)
        assert not {"delegate_task", "record_collaboration_route"} & set(value.tools)
        assert len(value.tools) == len(set(value.tools))


def test_main_inheritance_preserves_execution_and_rejects_retired_names():
    main = resolve_definition(AgentDefinition(name="zeekagent", type="main", extends="builtin"))
    assert main == definitions()["zeekagent"]
    for name in ("build", "deepbuild", "ultrabuild"):
        with pytest.raises(ServiceError):
            resolve_definition(AgentDefinition(name=name, type="main", extends="builtin"))


def test_builtin_inheritance_replaces_whole_lists_and_preserves_explicit_null():
    definition = AgentDefinition(
        name="zeekagent",
        type="main",
        extends="builtin",
        tools=[],
        model_ref=None,
        system_prompt="Custom testing instructions",
    )
    result = resolve_definition(definition)
    assert result.tools == []
    assert result.model_ref is None
    assert result.system_prompt == "Custom testing instructions"
    assert result.description == definitions()["zeekagent"].description
    assert result.extends is None


@pytest.mark.parametrize(
    "data",
    [
        b"name: tester\ntype: sub\n",
        b"name: tester\ntype: sub\nextends: null",
        b"name: tester\ntype: sub\nextends: builtin\ntools: [read_file, read_file]",
        b"name: tester\ntype: sub\nextends: builtin\nsub_agents: [architect]",
        b"name: tester\ntype: sub\nextends: builtin\nmodel: one\nmodel_ref: two",
        b"name: tester\nname: other\ntype: sub\nextends: builtin",
    ],
)
def test_incomplete_or_ambiguous_declarations_are_rejected(data):
    with pytest.raises(ServiceError):
        parse_agent(data)


def test_retired_model_alias_is_rejected():
    data = b"name: tester\ntype: sub\nextends: builtin\nmodel: provider/model\n"
    with pytest.raises(ServiceError):
        parse_agent(data)


def test_unknown_builtin_and_role_change_are_rejected():
    for name, kind in [("custom", "main"), ("build", "sub")]:
        with pytest.raises(ServiceError):
            resolve_definition(AgentDefinition(name=name, type=kind, extends="builtin"))
