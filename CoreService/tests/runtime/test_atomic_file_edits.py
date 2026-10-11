"""One guarded file operation applies a complete, ordered batch or none of it."""

from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.persistence.blobs import content_digest


async def test_edit_batch_uses_one_digest_and_one_durable_operation(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    requests = install_transport(
        execution,
        [
            (
                "edit_file",
                {
                    "path": "file.txt",
                    "expected_digest": content_digest(b"copy content"),
                    "edits": [
                        {"old_text": "copy", "new_text": "updated"},
                        {"old_text": "updated content", "new_text": "final content"},
                    ],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    copy, copies, _ = await services(execution, session)
    assert (Path(copy.root_path) / "file.txt").read_text() == "final content"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "succeeded"
    result = operation["result"]
    assert result["digest"] == content_digest(b"final content")
    _, before = await copies.artifacts.content(result["before_file_artifact_id"])
    _, after = await copies.artifacts.content(result["after_file_artifact_id"])
    assert before == b"copy content" and after == b"final content"
    assert len(requests) == 2


async def test_conflict_in_later_edit_rejects_entire_batch_before_operation(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(
        execution,
        [
            (
                "edit_file",
                {
                    "path": "file.txt",
                    "expected_digest": content_digest(b"copy content"),
                    "edits": [
                        {"old_text": "copy", "new_text": "updated"},
                        {"old_text": "not present", "new_text": "must not be written"},
                    ],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "file.txt").read_text() == "copy content"
    assert await effect_rows(runs, run.id) == []
    result = next(item for item in await messages(runs, session) if item["role"] == "tool")
    block = result["content_blocks"][0]
    assert block["data"]["status"] == "error"
    assert "Edit 2" in block["text"] and "No changes were written" in block["text"]


@pytest.mark.parametrize("version", [35, 36])
async def test_single_edit_schema_is_preserved_and_batch_is_only_exposed_to_new_runs(
    execution, tmp_path, version
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    prepare = runs.prepare_configuration

    async def frozen_version(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": version})

    runs.prepare_configuration = frozen_version
    requests = install_transport(
        execution,
        [
            (
                "edit_file",
                {
                    "path": "file.txt",
                    "expected_digest": content_digest(b"copy content"),
                    "old_text": "copy",
                    "new_text": "edited",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "file.txt").read_text() == "edited content"
    assert (await runs.get(run.id)).status == "succeeded"
    schema = next(
        tool["function"]["parameters"]
        for tool in requests[0]["tools"]
        if tool["function"]["name"] == "edit_file"
    )
    assert ("edits" in schema["properties"]) is (version >= 36)
