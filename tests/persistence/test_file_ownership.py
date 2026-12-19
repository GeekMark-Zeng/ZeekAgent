"""Whole-task ownership survives settlement and rejects stale execution leases."""

import os

import pytest
from sqlalchemy import insert

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    accept_main_files,
    activate_files,
    claim_files,
    has_active_files,
    records,
    require_write,
    settle_files,
)
from zeekagent.domain.errors import ServiceError


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "a.txt").write_text("a", encoding="utf-8")
    return root


async def claim(database, root, task="a", paths=None):
    async with database.transaction() as transaction:
        await claim_files(transaction.connection, "dev", task, root, paths or ["a.txt"])


async def activate(database, root, *, task="a", epoch=1, invocation="invocation-a"):
    async with database.transaction() as transaction:
        await activate_files(transaction.connection, "dev", task, root, invocation, epoch)


async def test_settled_files_cannot_be_reassigned_to_a_different_child(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "a", workspace, 1)
    with pytest.raises(ServiceError, match="already belongs"):
        await claim(database, workspace, task="b")
    async with database.engine.connect() as connection:
        assert not await has_active_files(connection, "dev", workspace)
        assert (await records(connection, "dev", workspace))[0]["task_id"] == "a"


async def test_another_development_cannot_claim_an_unfinished_developments_file(
    database, workspace
):
    await claim(database, workspace)
    with pytest.raises(ServiceError, match="another development"):
        async with database.transaction() as transaction:
            await claim_files(transaction.connection, "other", "other-owner", workspace, ["a.txt"])


async def test_another_development_cannot_write_below_a_reserved_directory(database, workspace):
    await claim(database, workspace)
    with pytest.raises(ServiceError, match="another development"):
        async with database.transaction() as transaction:
            await require_write(transaction.connection, "other", workspace, ".", recursive=True)


async def test_nested_workspace_roots_cannot_claim_the_same_physical_file(database, workspace):
    nested = workspace / "nested"
    nested.mkdir()
    (nested / "shared.txt").write_text("original", encoding="utf-8")
    await claim(database, workspace, paths=["nested/shared.txt"])
    with pytest.raises(ServiceError, match="another development"):
        async with database.transaction() as transaction:
            await claim_files(
                transaction.connection, "other", "other-owner", nested, ["shared.txt"]
            )
    async with database.engine.connect() as connection:
        assert await records(connection, "other", nested) == []


async def test_active_opaque_process_blocks_file_claim_before_ownership_is_recorded(
    database, workspace
):
    from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
    from zeekagent.adapters.storage.internal.persistence.process_tables import processes

    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(operations).values(
                id="opaque-command",
                version=1,
                owner_key="command",
                logical_key="launch",
                status="running",
                snapshot_json={"target": {"root_path": str(workspace)}},
            )
        )
        await transaction.connection.execute(
            insert(processes).values(
                id="active-process",
                version=1,
                operation_id="opaque-command",
                created_at="2026-10-12T00:00:00Z",
                updated_at="2026-10-12T00:00:00Z",
                status="running",
                snapshot_json={},
            )
        )
    with pytest.raises(ServiceError, match="opaque process"):
        await claim(database, workspace)
    async with database.engine.connect() as connection:
        assert await records(connection, "dev", workspace) == []


async def test_resuming_same_task_fences_old_attempt_without_changing_owner(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "a", workspace, 1)
    await activate(database, workspace, epoch=2, invocation="invocation-b")
    async with database.engine.connect() as connection:
        with pytest.raises(ServiceError, match="lease is no longer valid"):
            await require_write(
                connection,
                "dev",
                workspace,
                "a.txt",
                task_id="a",
                invocation_id="invocation-a",
                epoch=1,
            )
        await require_write(
            connection,
            "dev",
            workspace,
            "a.txt",
            task_id="a",
            invocation_id="invocation-b",
            epoch=2,
        )
    with pytest.raises(ServiceError, match="obsolete attempt"):
        async with database.transaction() as transaction:
            await settle_files(transaction.connection, "dev", "a", workspace, 1)


async def test_main_takeover_requires_settlement_and_permanently_prevents_child_resume(
    database, workspace
):
    await claim(database, workspace)
    await activate(database, workspace)
    async with database.engine.connect() as connection:
        with pytest.raises(ServiceError, match="original file owner"):
            await require_write(connection, "dev", workspace, "a.txt")
    with pytest.raises(ServiceError, match="Settle the child"):
        async with database.transaction() as transaction:
            await settle_files(transaction.connection, "dev", "a", workspace, 1, takeover=True)
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "a", workspace, 1)
        await settle_files(transaction.connection, "dev", "a", workspace, 1, takeover=True)
        await require_write(transaction.connection, "dev", workspace, "a.txt")
    with pytest.raises(ServiceError, match="taken over"):
        await activate(database, workspace, epoch=2)
    with pytest.raises(ServiceError, match="already belongs"):
        await claim(database, workspace, task="b")


async def test_claim_set_is_atomic_when_one_file_is_owned(database, workspace):
    await claim(database, workspace)
    with pytest.raises(ServiceError):
        await claim(database, workspace, task="b", paths=["new.txt", "a.txt"])
    async with database.engine.connect() as connection:
        assert [row["path"] for row in await records(connection, "dev", workspace)] == ["a.txt"]


@pytest.mark.parametrize("path", [".", "../a.txt", "*.txt", "folder/*", ".git/config", "a.txt "])
async def test_aggregate_traversal_and_alias_claims_are_rejected(database, workspace, path):
    with pytest.raises(ServiceError):
        await claim(database, workspace, paths=[path])


async def test_hardlinks_cannot_be_claimed_or_added_after_admission(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    os.link(workspace / "a.txt", workspace / "alias.txt")
    with pytest.raises(ServiceError, match="hard-link"):
        await claim(database, workspace, task="b", paths=["alias.txt"])
    async with database.engine.connect() as connection:
        with pytest.raises(ServiceError, match="hard-link"):
            await require_write(
                connection,
                "dev",
                workspace,
                "a.txt",
                task_id="a",
                invocation_id="invocation-a",
                epoch=1,
            )


async def test_directory_scope_cannot_overwrite_child_owned_descendants(database, workspace):
    (workspace / "nested").mkdir()
    await claim(database, workspace, paths=["nested/new.txt"])
    async with database.engine.connect() as connection:
        with pytest.raises(ServiceError, match="original file owner"):
            await require_write(connection, "dev", workspace, "nested", recursive=True)


async def test_root_identity_change_does_not_create_an_unowned_namespace(database, workspace):
    await claim(database, workspace)
    replacement = workspace.parent / "replacement"
    replacement.mkdir()
    with pytest.raises(ServiceError, match="identity changed"):
        await claim(database, replacement, task="b")


async def test_two_attempts_cannot_hold_the_same_task_write_lease(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    with pytest.raises(ServiceError, match="lease is active"):
        await activate(database, workspace, epoch=2, invocation="duplicate")


@pytest.mark.parametrize(
    "first,second", [("future", "future/child.txt"), ("future/child.txt", "future")]
)
async def test_nonexistent_file_and_descendant_cannot_be_claimed_by_separate_tasks(
    database,
    workspace,
    first,
    second,
):
    await claim(database, workspace, paths=[first])
    with pytest.raises(ServiceError, match="ancestor or descendant"):
        await claim(database, workspace, task="b", paths=[second])


async def test_neighboring_names_do_not_hide_an_ancestor_claim(database, workspace):
    with pytest.raises(ServiceError, match="ancestor or descendant"):
        await claim(database, workspace, paths=["future", "future-extra", "future/child.txt"])


async def test_main_acceptance_pins_changed_output_without_reviving_the_child(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "a", workspace, 1)
        await settle_files(transaction.connection, "dev", "a", workspace, 1, takeover=True)
    (workspace / "a.txt").write_bytes(b"primary implementation")
    async with database.transaction() as transaction:
        await accept_main_files(transaction.connection, "dev", "a", workspace)
    from zeekagent.adapters.storage.internal.persistence.blobs import content_digest

    async with database.engine.connect() as connection:
        row = (await records(connection, "dev", workspace))[0]
    assert row["settled_digest"] == content_digest(b"primary implementation")
    assert row["main_takeover"] and not row["active"]
    assert row["task_id"] == "a" and row["epoch"] == 1


async def test_main_cannot_accept_files_still_owned_by_a_child(database, workspace):
    await claim(database, workspace)
    await activate(database, workspace)
    with pytest.raises(ServiceError, match="taken over by main"):
        async with database.transaction() as transaction:
            await accept_main_files(transaction.connection, "dev", "a", workspace)
