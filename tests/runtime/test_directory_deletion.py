"""Recursive deletion keeps recoverable snapshots and refuses uncertain trees."""

from pathlib import Path

import pytest
from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.file_snapshots import SnapshotBlob


async def directory_session(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    copy, copies, _ = await services(execution, session)
    directory = Path(copy.root_path) / "folder"
    (directory / "nested" / "empty").mkdir(parents=True)
    (directory / "nested" / "binary.bin").write_bytes(b"\x00\xff\x01")
    (directory / ".env").write_bytes(b"EXAMPLE=value")
    return session, directory, copies


async def test_directory_delete_preserves_all_preimage_entries(execution, tmp_path):
    runs, driver, *_ = execution
    session, directory, copies = await directory_session(execution, tmp_path)
    install_transport(execution, [("delete_directory", {"path": "folder"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert not directory.exists()
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "succeeded"
    result = operation["result"]
    assert result["deleted_entries"] == 5
    assert result["before_tree_digest"] == operation["normalized_action"]["tree_digest"]
    async with runs.database.engine.connect() as connection:
        snapshots = {
            row["id"]: row["snapshot_json"]
            for row in (
                await connection.execute(
                    select(file_snapshots).where(
                        file_snapshots.c.id.in_(
                            [result["before_snapshot_id"], result["after_snapshot_id"]]
                        )
                    )
                )
            ).mappings()
        }
    before = SnapshotBlob.model_validate(snapshots[result["before_snapshot_id"]]["manifest"])
    after = SnapshotBlob.model_validate(snapshots[result["after_snapshot_id"]]["manifest"])
    assert copies.store.read_file(before, "folder/.env") == b"EXAMPLE=value"
    assert copies.store.read_file(before, "folder/nested/binary.bin") == b"\x00\xff\x01"
    assert "folder/nested/empty" in copies.store.verify(before).directories
    assert not any(item.path.startswith("folder/") for item in copies.store.verify(after).files)
    assert "folder" not in copies.store.verify(after).directories


@pytest.mark.parametrize("case", ["digest", "root", "git", "git_path", "link"])
async def test_invalid_directory_delete_has_no_effect(execution, tmp_path, monkeypatch, case):
    runs, driver, *_ = execution
    session, directory, _ = await directory_session(execution, tmp_path)
    arguments = {"path": "folder"}
    if case == "digest":
        arguments["expected_digest"] = "sha256:" + "0" * 64
    elif case == "root":
        arguments["path"] = "."
    elif case in {"git", "git_path"}:
        (directory / ".git").mkdir()
        if case == "git_path":
            arguments["path"] = "folder/.git"
    else:
        original = Path.is_symlink
        monkeypatch.setattr(
            Path, "is_symlink", lambda path: path == directory / ".env" or original(path)
        )
    requests = install_transport(execution, [("delete_directory", arguments)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    current = await runs.get(run.id)
    assert current.status == ("failed" if case in {"git", "git_path"} else "succeeded")
    if case in {"git", "git_path"}:
        assert "Nested repositories" in current.reason
        assert not requests
    assert (directory / ".env").read_bytes() == b"EXAMPLE=value"
    assert (directory / "nested/binary.bin").read_bytes() == b"\x00\xff\x01"
    assert await effect_rows(runs, run.id) == []
    if case not in {"git", "git_path"}:
        tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
        assert tool["content_blocks"][0]["data"]["status"] == "error"


async def test_directory_changed_after_snapshot_is_not_deleted(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session, directory, _ = await directory_session(execution, tmp_path)
    publish = FileMutationService.publish

    async def change_after_capture(self, *args):
        result = await publish(self, *args)
        (directory / "arrived.txt").write_text("new data")
        return result

    monkeypatch.setattr(FileMutationService, "publish", change_after_capture)
    install_transport(execution, [("delete_directory", {"path": "folder"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert (directory / "arrived.txt").read_text() == "new data"
    assert (directory / "nested/binary.bin").exists()
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "not_started"


async def test_partial_directory_delete_requires_reconciliation(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session, directory, _ = await directory_session(execution, tmp_path)

    def fail_after_first_entry(self, prepared, control):
        (directory / "nested/binary.bin").unlink()
        raise OSError("The directory effect was interrupted.")

    monkeypatch.setattr(FileWrites, "apply", fail_after_first_entry)
    requests = install_transport(execution, [("delete_directory", {"path": "folder"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "recovery_required"
    assert len(requests) == 1
    assert not (directory / "nested/binary.bin").exists()
    assert (directory / ".env").exists()
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "unknown"
