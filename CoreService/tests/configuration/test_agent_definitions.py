"""Agent parsing preserves explicit values and same-name builtin inheritance."""

import pytest

from zeekagent.builtin.agents import definitions
from zeekagent.configuration.agent_definitions import parse_agent, resolve_definition
from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.errors import ServiceError


def test_builtin_roles_and_one_level_permissions_match_declared_scope():
    values = definitions()
    assert set(values) == {
        "ultrabuild",
        "deepbuild",
        "plan",
        "code-reviewer",
        "architect",
        "tester",
        "researcher",
        "devops",
        "developer",
    }
    assert values["plan"].permission == "workspace_readonly"
    assert all(
        values[name].permission == "workspace_readonly" for name in values["plan"].sub_agents
    )
    assert all(not item.sub_agents for item in values.values() if item.type == "sub")


def test_ultrabuild_can_coordinate_owned_development():
    values = definitions()
    ultra = values["ultrabuild"]
    assert ultra.type == "main"
    assert ultra.collaboration_mode == "ultrabuild"
    assert "developer" in ultra.sub_agents
    assert {
        "start_agent_task",
        "get_agent_tasks",
        "wait_agent_tasks",
        "reply_agent_task",
        "cancel_agent_task",
    } <= set(ultra.tools)
    assert "start_agent_task" not in values["deepbuild"].tools
    assert "run_workflow" in ultra.tools
    assert "run_workflow" in values["deepbuild"].tools
    assert "developer" not in values["deepbuild"].sub_agents


def test_deepbuild_implements_locally_and_offers_only_auxiliary_delegates():
    deep = definitions()["deepbuild"]
    assert deep.type == "main"
    assert deep.collaboration_mode == "deepbuild"
    assert set(deep.sub_agents) == {"researcher", "tester", "code-reviewer"}
    assert {"write_file", "edit_file", "run_shell", "delegate_task"} <= set(deep.tools)
    assert "start_agent_task" not in deep.tools
    assert "run_workflow" in deep.tools
    assert {
        "get_agent_tasks",
        "reply_agent_task",
        "wait_agent_tasks",
        "cancel_agent_task",
    } <= set(deep.tools)


def test_developer_has_native_edits_and_no_unbounded_shell_or_recursive_delegation():
    developer = definitions()["developer"]
    assert developer.type == "sub"
    assert {"write_file", "edit_file", "delete_file", "report_agent_blocked"} <= set(
        developer.tools
    )
    assert not {"run_shell", "delete_directory", "delegate_task", "start_agent_task"} & set(
        developer.tools
    )


def test_inheriting_modes_preserves_strategy_and_rejects_retired_build():
    for name in ("ultrabuild", "deepbuild"):
        mode = resolve_definition(AgentDefinition(name=name, type="main", extends="builtin"))
        assert mode.collaboration_mode == name
    with pytest.raises(ServiceError):
        resolve_definition(AgentDefinition(name="build", type="main", extends="builtin"))


def test_builtin_inheritance_replaces_whole_lists_and_preserves_explicit_null():
    definition = AgentDefinition(
        name="tester",
        type="sub",
        extends="builtin",
        tools=[],
        model_ref=None,
        system_prompt="Custom testing instructions",
    )
    result = resolve_definition(definition)
    assert result.tools == []
    assert result.model_ref is None
    assert result.system_prompt == "Custom testing instructions"
    assert result.description == definitions()["tester"].description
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
