"""Dependency declarations narrow checks; they cannot include unfinished owned files."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotFile
from zeekagent.domain.processes import CommandInput
from zeekagent.modules.execution.internal.runtime.command_inputs import check_command_inputs


def snapshot():
    return {
        "manifest": FileManifest(
            files=tuple(
                SnapshotFile(path=path, digest="sha256:" + "0" * 64, byte_length=0)
                for path in ["tests/independent.test.mjs", "js/sprites.js"]
            )
        ),
        "excluded_task_ids": ["child"],
        "excluded_task_paths": {"js/sprites.js": "child"},
    }


def test_whole_suite_waits_for_dependencies_but_declared_independent_test_can_run():
    args = {"program": "node", "argv": ["--test", "tests/independent.test.mjs"]}
    with pytest.raises(ServiceError) as error:
        check_command_inputs(snapshot(), CommandInput(**args))
    assert error.value.details["excluded_task_ids"] == ["child"]
    check_command_inputs(
        snapshot(), CommandInput(**args, input_paths=["tests/independent.test.mjs"])
    )


def test_baseline_version_of_child_owned_file_cannot_satisfy_current_dependency():
    with pytest.raises(ServiceError) as error:
        check_command_inputs(
            snapshot(), CommandInput(program="node", argv=["--check", "js/sprites.js"])
        )
    assert error.value.details["missing_paths"] == ["js/sprites.js"]


def test_environment_probe_remains_available_while_developers_run():
    check_command_inputs(snapshot(), CommandInput(program="node", argv=["--version"]))


def test_script_argument_is_not_mistaken_for_a_required_input_file():
    check_command_inputs(
        snapshot(),
        CommandInput(program="node", argv=["tests/independent.test.mjs", "new-output.js"]),
    )


@pytest.mark.parametrize("path", ["../other", "C:/secret", "src/*", ".git/config"])
def test_input_declarations_cannot_expand_file_authority(path):
    with pytest.raises(ValidationError):
        CommandInput(program="node", input_paths=[path])
