"""Strict component validation precedes all package dependency installation and activation."""

import json

import pytest
import yaml

from tests.api.test_workflow_conversion import document as document
from zeekagent.adapters.engines.runtime.execution.internal.configuration.packages import (
    parse_package,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.workflows import WorkflowDocument


def skill(name="sample"):
    return f"---\nname: {name}\ndescription: Test skill\n---\nKeep supported evidence.\n".encode()


def manifest(**changes):
    return {
        "schema_version": "1.0",
        "name": "example",
        "version": "1.0.0",
        "components": {"skills": ["skills/sample"]},
        **changes,
    }


def test_plugin_preserves_all_component_definitions_without_executing_them(document):
    files = {
        "plugin.json": json.dumps(
            manifest(
                components={
                    "skills": ["skills/sample"],
                    "mcp": ["mcp.json"],
                    "workflows": ["workflow.yaml"],
                }
            )
        ).encode(),
        "skills/sample/SKILL.md": skill(),
        "skills/sample/references/file.txt": b"Reference evidence",
        "mcp.json": json.dumps(
            {
                "mcpServers": {
                    "local": {
                        "connection": {
                            "transport": "stdio",
                            "execution_mode": "trusted_local",
                            "command": "python",
                            "args": ["server.py"],
                        }
                    }
                }
            }
        ).encode(),
        "server.py": b"raise RuntimeError('Never execute during parsing')",
        "workflow.yaml": yaml.safe_dump(document).encode(),
    }
    package, preserved = parse_package(files, "plugin", InstallationSettings())
    assert preserved == files
    assert [component.kind for component in package.components] == ["skill", "mcp", "workflow"]
    assert package.components[0].resource_paths == ["references/file.txt"]
    assert WorkflowDocument.model_validate(
        package.components[2].definition
    ) == WorkflowDocument.model_validate(document)


@pytest.mark.parametrize(
    "change",
    [
        {"unknown": True},
        {"version": "latest"},
        {"components": {"skills": ["../outside"]}},
        {"components": {"skills": ["skills/missing"]}},
        {"components": {"skills": ["skills/sample", "skills/sample"]}},
        {"requirements": {"install_script": "run code"}},
    ],
)
def test_invalid_manifest_is_rejected_before_installation(change):
    files = {
        "plugin.json": json.dumps(manifest(**change)).encode(),
        "skills/sample/SKILL.md": skill(),
    }
    with pytest.raises(ServiceError) as error:
        parse_package(files, "plugin", InstallationSettings())
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_unknown_skill_frontmatter_is_rejected_for_new_imports():
    with pytest.raises(ServiceError) as error:
        parse_package(
            {"SKILL.md": skill().replace(b"description:", b"unexpected: value\ndescription:")},
            "skill",
            InstallationSettings(),
        )
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_single_archive_wrapper_is_removed_without_changing_skill_or_resources():
    package, files = parse_package(
        {"repository-main/SKILL.md": skill(), "repository-main/tool.py": b"print('tool')"},
        "skill",
        InstallationSettings(),
        executable_paths={"repository-main/tool.py"},
    )
    assert package.name == "sample"
    assert set(files) == {"SKILL.md", "tool.py"}
    assert package.executable_paths == ["tool.py"]
    regular, _ = parse_package(files, "skill", InstallationSettings())
    assert regular.digest != package.digest


def test_v2_code_nodes_cannot_be_activated_through_a_plugin(document):
    document["nodes"]["draft"]["type"] = "code"
    files = {
        "plugin.json": json.dumps(manifest(components={"workflows": ["workflow.yaml"]})).encode(),
        "workflow.yaml": yaml.safe_dump(document).encode(),
    }
    with pytest.raises(ServiceError) as error:
        parse_package(files, "plugin", InstallationSettings())
    assert error.value.code in {ErrorCode.NODE_TYPE_NOT_SUPPORTED, ErrorCode.INVALID_WORKFLOW}
