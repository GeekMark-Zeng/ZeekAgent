"""Agent parsing preserves explicit values and same-name builtin inheritance."""

import pytest

from zeekagent.builtin.agents import definitions
from zeekagent.configuration.agent_definitions import parse_agent, resolve_definition
from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.errors import ServiceError


def test_builtin_roles_and_one_level_permissions_match_declared_scope():
    values = definitions()
    assert set(values) == {
        "build",
        "plan",
        "code-reviewer",
        "architect",
        "tester",
        "researcher",
        "devops",
    }
    assert values["plan"].permission == "workspace_readonly"
    assert all(
        values[name].permission == "workspace_readonly" for name in values["plan"].sub_agents
    )
    assert all(not item.sub_agents for item in values.values() if item.type == "sub")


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


def test_legacy_model_alias_is_diagnosed_without_mutating_the_source():
    data = b"name: tester\ntype: sub\nextends: builtin\nmodel: provider/model\n"
    definition, diagnostics = parse_agent(data)
    assert definition.model_ref == "provider/model"
    assert [item.code for item in diagnostics] == ["legacy_agent_model"]


def test_unknown_builtin_and_role_change_are_rejected():
    for name, kind in [("custom", "main"), ("build", "sub")]:
        with pytest.raises(ServiceError):
            resolve_definition(AgentDefinition(name=name, type=kind, extends="builtin"))
