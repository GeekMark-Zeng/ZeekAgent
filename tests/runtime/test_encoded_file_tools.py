"""Native byte tools retain permissions, frozen schemas, and durable raw artifacts."""

import base64
import json
from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.changesets import (
    ChangeSetService,
)
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.changes import ChangeSetCreate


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
    assert (original / "image.bin").read_bytes() == data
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


@pytest.mark.parametrize("disable", [False, True])
async def test_invalid_encoding_or_live_permission_revocation_has_no_effect(
    execution, tmp_path, disable
):
    runs, driver, _, _, path, config = execution
    session = await workspace_session(execution, tmp_path / "project")

    agent_path = path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[write_file]\n")

    def revoke():
        agent_path.write_text(declaration + "[read_file]\n")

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


@pytest.mark.parametrize("condition", ["allowed", "stale_source", "write_only"])
async def test_native_source_copy_requires_unchanged_readable_source(
    execution, tmp_path, condition
):
    runs, driver, _, _, path, _ = execution
    original = tmp_path / "project"
    session = await workspace_session(execution, original)
    copy, _, _ = await services(execution, session)
    data = b"\xef\xbb\xbfconst game = 'existing';\r\n\x00\xff"
    (Path(copy.root_path) / "source.js").write_bytes(data)
    if condition == "write_only":
        declaration = path.parent / "agents/zeekagent.yaml"
        declaration.parent.mkdir(exist_ok=True)
        declaration.write_text(
            "name: zeekagent\ntype: main\nextends: builtin\ntools: [write_file]\n"
        )
    install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": "new/game.js",
                    "source_path": "source.js",
                    "source_digest": content_digest(
                        data if condition != "stale_source" else b"old"
                    ),
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    result = tool["content_blocks"][0]
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.run_delivery_context import (
        RunDeliveryContext,
    )

    outcome = await RunDeliveryContext(runs.database, run).read()
    expected_copies = 1 if condition == "allowed" else 0
    assert f'"source_copy_operations":{expected_copies}' in outcome
    if condition == "allowed":
        assert result["data"]["status"] == "success"
        assert (original / "new/game.js").read_bytes() == data
        assert json.loads(result["text"])["digest"] == content_digest(data)
        assert len(await effect_rows(runs, run.id)) == 1
    else:
        assert result["data"]["status"] == "error"
        assert not (Path(copy.root_path) / "new/game.js").exists()
        assert not (original / "new/game.js").exists()
        assert await effect_rows(runs, run.id) == []
