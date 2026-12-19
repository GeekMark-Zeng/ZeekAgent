"""Coordinated file writes survive interruptions without replacing external edits."""

import asyncio
import os
import threading
from pathlib import Path

import pytest
from sqlalchemy import insert, select

from tests.persistence import test_transactions as fixtures
from zeekagent.adapters.engines.runtime.execution.internal.configuration.mutations import (
    ConfigurationMutations,
)
from zeekagent.adapters.filesystem.internal.configuration.atomic_file import (
    bytes_digest,
    read_revision,
)
from zeekagent.adapters.filesystem.internal.configuration.files import (
    ConfigurationDocument,
    read_document,
)
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import MutationResult
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError

connections = fixtures.connections
database = fixtures.database


def test_revision_digest_describes_the_returned_document_across_file_replacements(
    tmp_path, monkeypatch
):
    path = tmp_path / "config.yaml"
    first, second = b"settings: {model_ref: first}\n", b"settings: {model_ref: second}\n"
    path.write_bytes(first)
    contents = iter((first, second, first))
    open_file = Path.open

    def open_current(candidate, mode="r", *args, **kwargs):
        if candidate == path and mode == "rb":
            temporary = tmp_path / "edited.yaml"
            temporary.write_bytes(next(contents, first))
            temporary.replace(path)
        return open_file(candidate, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_current)
    try:
        revision = read_revision(tmp_path, workspace=False)
    except ServiceError as error:
        assert error.code == ErrorCode.DEPENDENCY_CONFLICT
    else:
        values = {"first": first, "second": second}
        assert revision.digest == bytes_digest(values[revision.document.settings["model_ref"]])


@pytest.fixture
def journal(database, tmp_path):
    return ConfigurationMutations(database, tmp_path / "locks")


async def finalize(transaction, payload):
    await transaction.connection.execute(
        insert(service_meta).values(key="applied", value_json=payload)
    )
    return MutationResult(status_code=201, body=payload)


async def prepare(journal, tmp_path, operation_id="change", value="first"):
    revision = read_revision(tmp_path, workspace=False)
    await journal.prepare(
        operation_id,
        revision,
        ConfigurationDocument(settings={"default_model_ref": value}),
        {"value": value},
    )
    return revision


async def test_file_and_database_publish_once_for_concurrent_retries(journal, database, tmp_path):
    await prepare(journal, tmp_path)
    assert not (tmp_path / "config.yaml").exists()
    results = await asyncio.gather(*(journal.apply("change", finalize) for _ in range(4)))
    assert all(result.body == {"value": "first"} for result in results)
    assert read_document(tmp_path / "config.yaml").settings == {"default_model_ref": "first"}
    async with database.engine.connect() as connection:
        assert await connection.scalar(
            select(service_meta.c.value_json).where(service_meta.c.key == "applied")
        ) == {"value": "first"}
    assert await journal.pending() == []


async def test_prepared_write_is_recovered_after_reopening_the_database(tmp_path):
    original = Connections(AppSettings(data_dir=tmp_path))
    await original.open()
    try:
        journal = ConfigurationMutations(original.business, tmp_path / "locks")
        await prepare(journal, tmp_path)
    finally:
        await original.close()
    reopened = Connections(AppSettings(data_dir=tmp_path))
    await reopened.open()
    try:
        journal = ConfigurationMutations(reopened.business, tmp_path / "locks")
        assert await journal.pending() == ["change"]
        result = await journal.apply("change", finalize)
        assert result.body == {"value": "first"}
        assert read_document(tmp_path / "config.yaml").settings["default_model_ref"] == "first"
    finally:
        await reopened.close()


async def test_database_failure_keeps_intent_and_recovery_does_not_rewrite_the_file(
    journal, tmp_path
):
    await prepare(journal, tmp_path)

    async def fail_after_projection(transaction, payload):
        await finalize(transaction, payload)
        raise RuntimeError("Injected failure before commit")

    with pytest.raises(RuntimeError, match="Injected"):
        await journal.apply("change", fail_after_projection)
    path = tmp_path / "config.yaml"
    written_at = path.stat().st_mtime_ns
    assert await journal.pending() == ["change"]
    result = await journal.apply("change", finalize)
    assert result.body == {"value": "first"}
    assert path.stat().st_mtime_ns == written_at


async def test_recovery_preserves_conflicting_external_edits(journal, tmp_path):
    await prepare(journal, tmp_path)
    path = tmp_path / "config.yaml"
    external = b"settings: {default_model_ref: external}\n"
    path.write_bytes(external)
    with pytest.raises(ServiceError) as failure:
        await journal.apply("change", finalize)
    assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert path.read_bytes() == external
    assert (await journal.get("change"))["state"] == "conflict"
    assert await journal.pending() == []
    await prepare(journal, tmp_path, "new-change", "second")
    assert (await journal.apply("new-change", finalize)).body == {"value": "second"}


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows file sharing semantics.")
@pytest.mark.parametrize("reader", ["released", "edited", "held"])
async def test_configuration_replacement_with_a_concurrent_windows_reader(
    journal, tmp_path, monkeypatch, reader
):
    target = tmp_path / "config.yaml"
    before = b"settings: {default_model_ref: original}\n"
    external = b"settings: {default_model_ref: external}\n"
    target.write_bytes(before)
    await prepare(journal, tmp_path)
    replace = os.replace
    unlink = Path.unlink
    observed = False
    held = None

    def reading(src, dst):
        nonlocal observed, held
        if dst != target or (observed and reader != "held"):
            return replace(src, dst)
        observed = True
        if reader == "held":
            if held is None:
                held = Path(src).open("rb")
            return replace(src, dst)
        try:
            with Path(src).open("rb"):
                return replace(src, dst)
        except PermissionError as error:
            assert error.winerror == 32
            if reader == "edited":
                target.write_bytes(external)
            raise

    def release_on_cleanup(path, *args, **kwargs):
        if held is not None and path == Path(held.name):
            try:
                return unlink(path, *args, **kwargs)
            finally:
                held.close()
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", reading)
        patch.setattr(Path, "unlink", release_on_cleanup)
        if reader == "released":
            result = await journal.apply("change", finalize)
            assert result.status_code == 201
        else:
            with pytest.raises(ServiceError) as failure:
                await journal.apply("change", finalize)
            if reader == "edited":
                assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
                assert target.read_bytes() == external and await journal.pending() == []
            else:
                assert failure.value.status_code == 503 and failure.value.retryable
                assert target.read_bytes() == before and await journal.pending() == ["change"]
    assert observed and not list(tmp_path.glob(".config-*.tmp"))
    if reader != "edited":
        assert (await journal.apply("change", finalize)).body == {"value": "first"}
        assert read_document(target).settings == {"default_model_ref": "first"}


async def test_only_one_pending_intent_can_target_a_configuration_file(journal, tmp_path):
    await prepare(journal, tmp_path)
    with pytest.raises(ServiceError) as failure:
        await prepare(journal, tmp_path, "competing", "second")
    assert failure.value.details["operation_id"] == "change"
    assert await journal.pending() == ["change"]


async def test_stale_source_revision_cannot_be_prepared(journal, tmp_path):
    revision = read_revision(tmp_path, workspace=False)
    path = tmp_path / "config.yaml"
    path.write_text("settings: {default_model_ref: changed}\n", encoding="utf-8")
    with pytest.raises(ServiceError) as failure:
        await journal.prepare("stale", revision, ConfigurationDocument(), {})
    assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert await journal.pending() == []


async def test_reused_operation_id_requires_identical_semantics(journal, tmp_path):
    revision = await prepare(journal, tmp_path)
    with pytest.raises(ServiceError) as failure:
        await journal.prepare("change", revision, ConfigurationDocument(), {"value": "other"})
    assert failure.value.code == ErrorCode.IDEMPOTENCY_CONFLICT
    assert (await journal.apply("change", finalize)).body == {"value": "first"}


async def test_workspace_write_targets_only_its_managed_configuration(journal, tmp_path):
    root_file = tmp_path / "config.yaml"
    root_file.write_text("settings: {default_model_ref: user}\n", encoding="utf-8")
    await journal.prepare(
        "workspace-change",
        read_revision(tmp_path, workspace=True),
        ConfigurationDocument(settings={"model_ref": "workspace"}),
        {"scope": "workspace"},
    )
    assert (await journal.apply("workspace-change", finalize)).body == {"scope": "workspace"}
    assert read_document(root_file).settings["default_model_ref"] == "user"
    assert read_document(tmp_path / ".zeek" / "config.yaml").settings == {"model_ref": "workspace"}


def test_nonregular_configuration_sources_are_rejected(tmp_path):
    (tmp_path / "config.yaml").mkdir()
    with pytest.raises(ServiceError) as failure:
        read_revision(tmp_path, workspace=False)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED


async def test_cancel_waits_for_os_write_and_leaves_recoverable_intent(
    journal, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.runtime.execution.internal.configuration import (
        mutations as mutations,
    )

    await prepare(journal, tmp_path)
    started = threading.Event()
    release = threading.Event()
    original = mutations.replace_configuration

    def held_write(*args, **kwargs):
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("Test did not release the write")
        original(*args, **kwargs)

    monkeypatch.setattr(mutations, "replace_configuration", held_write)
    task = asyncio.create_task(journal.apply("change", finalize))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await journal.pending() == ["change"]
    assert read_document(tmp_path / "config.yaml").settings["default_model_ref"] == "first"
    assert (await journal.apply("change", finalize)).body == {"value": "first"}
