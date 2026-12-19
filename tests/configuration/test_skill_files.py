"""Skill parsing is strict and discovery isolates invalid sources without unsafe fallback."""

import os

import pytest

from zeekagent.adapters.engines.runtime.execution.internal.configuration.skill_discovery import (
    SkillRoot,
    discover_skills,
    effective_skills,
    resolve_skill,
    skill_roots,
)
from zeekagent.adapters.filesystem.internal.configuration.skill_files import (
    parse_skill,
    read_skill,
    render_skill,
    skill_resources,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.skills import SkillDefinition


def definition(name="example", **kwargs):
    return SkillDefinition(
        name=name,
        description="Use for example tasks.",
        body="\nInstructions stay intact.\n",
        **kwargs,
    )


def write_skill(root, name="example", **kwargs):
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_bytes(render_skill(definition(name, **kwargs)))
    return directory


def test_standard_frontmatter_roundtrips_without_expanding_permissions():
    original = definition(allowed_tools=["read_file", "Bash(git:*)"], metadata={"version": "1.0"})
    data = render_skill(original)
    parsed = parse_skill(data, directory_name="example")
    assert parsed.definition == original
    assert b"allowed-tools:" in data and b"allowed_tools:" not in data
    assert [item.code for item in parsed.diagnostics] == ["skill_tools_are_not_grants"]
    assert parsed.digest.startswith("sha256:")


def test_nonstandard_skill_metadata_is_rejected():
    data = (
        b"---\nname: example\ndescription: Use for example tasks.\ntriggers: [ignored]\n"
        b"metadata:\n  version: 1\nallowed-tools: [read_file]\n---\nKeep the full body.\n"
    )
    with pytest.raises(ServiceError):
        parse_skill(data, directory_name="example")


def test_quoted_tool_selectors_preserve_spaces_and_windows_backslashes():
    original = definition(allowed_tools=["Bash(git status:*)", r"Read(C:\\docs)"])
    assert parse_skill(render_skill(original)).definition.allowed_tools == original.allowed_tools


@pytest.mark.parametrize(
    "data",
    [
        b"---\nname: one\nname: two\ndescription: description\n---\nbody",
        b"---\nname: example\ndescription: &x description\nmetadata: {other: *x}\n---\nbody",
        b"---\n!!python/object/apply:builtins.print ['Executed']\n---\nbody",
        b"No frontmatter",
    ],
)
def test_invalid_or_executable_yaml_is_rejected_without_side_effects(data, capsys):
    with pytest.raises(ServiceError):
        parse_skill(data)
    assert capsys.readouterr().out == ""


def test_skill_resource_tree_is_bounded_and_does_not_include_git_metadata(tmp_path):
    directory = write_skill(tmp_path)
    (directory / "references").mkdir()
    (directory / "references" / "guide.md").write_text("reference")
    (directory / ".git").mkdir()
    (directory / ".git" / "config").write_text("not a skill resource")
    assert read_skill(directory).definition == definition()
    assert skill_resources(directory) == ["references/guide.md"]
    with pytest.raises(ServiceError) as error:
        skill_resources(directory, max_files=1)
    assert error.value.status_code == 413


def test_linked_skill_definition_is_not_read(tmp_path):
    original = write_skill(tmp_path / "source")
    linked = tmp_path / "linked" / "example"
    linked.mkdir(parents=True)
    os.link(original / "SKILL.md", linked / "SKILL.md")
    with pytest.raises(ServiceError) as error:
        read_skill(linked)
    assert error.value.status_code == 403


def test_source_priority_preserves_plugin_namespaces_and_reports_bare_ambiguity(tmp_path):
    home, data, workspace = (tmp_path / name for name in ("home", "data", "project"))
    roots = skill_roots(home, data, workspace, "workspace")
    for root in roots:
        write_skill(root.path)
    plugin = SkillRoot(tmp_path / "plugin", "plugin", plugin_namespace="example-plugin")
    write_skill(plugin.path)
    found = discover_skills([*roots, plugin])
    assert len(found.skills) == 5 and found.diagnostics == []
    effective = effective_skills(found.skills)
    assert {item.root.scope for item in effective} == {"workspace_zeek", "plugin"}
    assert resolve_skill(found.skills, "workspace:workspace:example").root.scope == "workspace_zeek"
    assert resolve_skill(found.skills, "example-plugin/example").root == plugin
    with pytest.raises(ServiceError) as error:
        resolve_skill(found.skills, "example")
    assert error.value.status_code == 409


@pytest.mark.parametrize("budget", [{"max_entries": 1}, {"max_definition_bytes": 1}])
def test_discovery_budget_exhaustion_marks_catalog_incomplete(tmp_path, budget):
    write_skill(tmp_path, "one")
    write_skill(tmp_path, "two")
    found = discover_skills([SkillRoot(tmp_path, "user_common")], **budget)
    assert found.complete is False
    assert found.diagnostics


def test_invalid_override_reports_scope_and_preserves_valid_sources(tmp_path):
    builtin = SkillRoot(tmp_path / "builtin", "builtin")
    common = SkillRoot(tmp_path / "common", "user_common")
    managed = SkillRoot(tmp_path / "managed", "user_zeek")
    plugin = SkillRoot(tmp_path / "plugin", "plugin", plugin_namespace="separate")
    write_skill(builtin.path, "broken")
    write_skill(common.path, "broken")
    write_skill(common.path, "independent")
    write_skill(plugin.path, "broken")
    invalid = write_skill(managed.path, "broken")
    (invalid / "SKILL.md").write_text("Invalid frontmatter")
    found = discover_skills([builtin, common, managed, plugin])
    assert [item.qualified_name for item in found.skills] == [
        "builtin:broken",
        "user:broken",
        "user:independent",
        "separate/broken",
    ]
    assert [(item.root, item.directory) for item in found.unavailable] == [(managed, invalid)]
    assert found.complete is True
    assert found.diagnostics[0].path == str(invalid)
