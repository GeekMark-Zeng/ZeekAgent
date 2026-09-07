"""Native byte tools retain permissions, frozen schemas, and durable raw artifacts."""

import base64
import json
from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.application.changesets import ChangeSetService
from zeekagent.domain.changes import ChangeSetCreate
from zeekagent.persistence.blobs import content_digest


async def test_binary_write_is_downloadable_and_included_in_review(execution, tmp_path):
    runs, driver, *_ = execution
    original = tmp_path / "project"
    session = await workspace_session(execution, original)
    data = bytes(range(256))
    requests = install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": "image.bin",
                    "content": base64.b64encode(data).decode(),
                    "encoding": "base64",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, copies, jobs = await services(execution, session)
    assert (Path(copy.root_path) / "image.bin").read_bytes() == data
    assert not (original / "image.bin").exists()
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "succeeded"
    result = operation["result"]
    assert result["digest"] == content_digest(data)
    metadata, content = await copies.artifacts.content(result["after_file_artifact_id"])
    assert content == data
    assert metadata.digest == content_digest(data)
    assert len(requests) == 2
    changes = ChangeSetService(runs.database, copies, jobs)
    await changes.create(copy.id, ChangeSetCreate(), copy.version, "review")
    lease = await jobs.claim_next({"changeset"})
    reviewed = await changes.execute(lease)
    await jobs.finish(lease, "succeeded", result=reviewed)
    proposal = next(
        item
        for item in (await changes.files(reviewed.changeset_id)).items
        if item.path == "image.bin"
    )
    assert proposal.after_hash == content_digest(data)
    assert proposal.after_state.byte_length == len(data)
    assert proposal.binary is True
    assert proposal.diff_omitted_reason == "binary"


async def test_native_binary_read_digest_can_guard_overwrite_and_delete(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path) / "file.bin"
    target.write_bytes(b"\x00\xff\x01")
    install_transport(execution, [("read_file", {"path": "file.bin", "encoding": "base64"})])
    first = await accept(runs, session)
    await driver.execute(await runs.claim("reader"))
    assert (await runs.get(first.id)).status == "succeeded"
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    read = json.loads(tool["content_blocks"][0]["text"])
    assert base64.b64decode(read["content"]) == target.read_bytes()
    execution[3].clear()
    data = b"\x01\xfe"
    install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": "file.bin",
                    "content": base64.b64encode(data).decode(),
                    "encoding": "base64",
                    "expected_digest": read["digest"],
                },
            )
        ],
    )
    second = await accept(runs, session, key="overwrite")
    await driver.execute(await runs.claim("writer"))
    assert (await runs.get(second.id)).status == "succeeded"
    (operation,) = await effect_rows(runs, second.id)
    assert target.read_bytes() == data
    execution[3].clear()
    install_transport(
        execution,
        [
            (
                "delete_file",
                {
                    "path": "file.bin",
                    "expected_digest": operation["result"]["digest"],
                },
            )
        ],
    )
    third = await accept(runs, session, key="delete")
    await driver.execute(await runs.claim("deleter"))
    assert (await runs.get(third.id)).status == "succeeded"
    assert not target.exists()
    assert (await effect_rows(runs, third.id))[0]["status"] == "succeeded"


@pytest.mark.parametrize("version,mode", [(3, "build"), (4, "plan")])
async def test_old_runs_and_plan_keep_text_only_write_schema(execution, tmp_path, version, mode):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", mode)
    prepare = runs.prepare_configuration

    async def previous(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": version})

    runs.prepare_configuration = previous
    requests = install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": ".plan/data.bin",
                    "content": "AP8=",
                    "encoding": "base64",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    schema = next(
        item["function"]
        for item in requests[0]["tools"]
        if item["function"]["name"] == "write_file"
    )
    assert "encoding" not in schema["parameters"]["properties"]
    assert await effect_rows(runs, run.id) == []
    copy, _, _ = await services(execution, session)
    assert not (Path(copy.root_path) / ".plan/data.bin").exists()
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"


@pytest.mark.parametrize("disable", [False, True])
async def test_invalid_encoding_or_live_permission_revocation_has_no_effect(
    execution, tmp_path, disable
):
    runs, driver, _, _, path, config = execution
    session = await workspace_session(execution, tmp_path / "project")

    def revoke():
        config["settings"]["permissions"] = {"allowed_tools": ["read_file"]}
        path.write_text(json.dumps(config))

    install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": "file.bin",
                    "content": "AP8=" if disable else "not base64",
                    "encoding": "base64",
                },
            )
        ],
        revoke if disable else None,
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []
    copy, _, _ = await services(execution, session)
    assert not (Path(copy.root_path) / "file.bin").exists()
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"
