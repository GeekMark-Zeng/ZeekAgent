"""Read live Git state and immutable task changes without changing project files."""

import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import insert

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_working_copies import create_session, finish_copy
from tests.persistence.test_workspace_capture import init_git, native
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.serialization import utc_now


async def register(client, root):
    response = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_scrolling_a_large_git_change_keeps_the_original_file_version(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    path = root / "large.txt"
    path.write_bytes((b"x" * 210 + b"\n") * 21000 + b"original tail\n")
    other = root / "other.txt"
    other.write_text("other")
    identifier = await register(client, root)
    url = f"/api/v1/workspaces/{identifier}/git-diff"
    query = {"path": path.name, "area": "untracked", "view": "diff"}
    first = await client.get(url, params=query)
    assert first.status_code == 200, first.text
    page = first.json()["page"]
    assert page["total_rows"] == 21001
    assert 0 < len(page["rows"]) < 400
    path.write_bytes(b"live replacement\n")
    pinned = {**query, "document_id": page["document_id"]}
    tail = await client.get(url, params={**pinned, "offset": 21000})
    assert tail.json()["page"]["rows"][0]["content"] == "original tail"
    assert (await client.get(url, params={**pinned, "path": other.name})).status_code == 409
    fresh = await client.get(url, params=query)
    assert fresh.json()["page"]["rows"][0]["content"] == "live replacement"


async def test_paged_review_indexes_replacements_across_page_boundaries(app, client, tmp_path):
    _, session, run_id = await task(app, client, tmp_path)
    common = b"unchanged\n" * 150
    deleted = b"".join(f"old-{i}\n".encode() for i in range(80))
    added = b"".join(f"new-{i}\n".encode() for i in range(70))
    before = await saved_file(client, session, common + deleted + common, "before")
    after = await saved_file(client, session, common + added + common, "after")
    await record_effect(app, session, run_id, "operation_edit", before, after)
    url = f"/api/v1/runs/{run_id}/change-diff"
    query = {"path": "game.js", "view": "diff"}
    first = await client.get(url, params=query)
    assert first.status_code == 200, first.text
    page = first.json()["page"]
    assert page["change_spans"] == [[4, 80, 70, 80, 70]]
    assert len(page["rows"]) < 80
    assert_design_schema("FileChangePreview", first.json())
    pinned = {**query, "document_id": page["document_id"]}
    counterpart = await client.get(url, params={**pinned, "offset": 84})
    assert counterpart.json()["page"]["rows"][0]["content"] == "new-0"
    assert "change_spans" not in counterpart.json()["page"]
    full = await client.get(url, params={**pinned, "view": "full"})
    assert full.json()["page"]["change_spans"] == [[150, 80, 70, 80, 70]]
    source = await client.get(url, params={**pinned, "view": "after"})
    assert "change_spans" not in source.json()["page"]


async def test_task_full_file_views_preserve_unchanged_lines_and_long_line_tail(
    app, client, tmp_path
):
    _, session, run_id = await task(app, client, tmp_path)
    common = b"unchanged\n" * 150
    before = await saved_file(client, session, common + b"old\n", "before")
    after = await saved_file(client, session, common + b"z" * 9000 + b"<tail>\n", "after")
    await record_effect(app, session, run_id, "operation_edit", before, after)
    url = f"/api/v1/runs/{run_id}/change-diff"
    first = await client.get(url, params={"path": "game.js", "view": "diff"})
    assert first.status_code == 200, first.text
    page = first.json()["page"]
    assert page["total_rows"] < 150
    pinned = {"path": "game.js", "document_id": page["document_id"]}
    left = await client.get(url, params={**pinned, "view": "before", "offset": 149})
    assert [row["content"] for row in left.json()["page"]["rows"]] == ["unchanged", "old"]
    right = await client.get(url, params={**pinned, "view": "after", "offset": 150})
    rows = right.json()["page"]["rows"]
    assert "".join(row["content"] for row in rows) == "z" * 9000 + "<tail>"
    assert all(row["number"] == 151 for row in rows)
    overview = await client.get(url, params={**pinned, "view": "full"})
    assert overview.json()["page"]["change_spans"] == [[150, 1, len(rows), 1, 1]]
    full = await client.get(url, params={**pinned, "view": "full", "offset": 149})
    assert [row["kind"] for row in full.json()["page"]["rows"][:3]] == [
        "normal",
        "removed",
        "added",
    ]


async def test_git_view_separates_index_worktree_and_untracked_without_writing(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    (root / "game.js").write_bytes(b"base\n")
    native(root, "add", ".")
    native(root, "commit", "-m", "Base")
    (root / "game.js").write_bytes(b"staged\n")
    native(root, "add", "game.js")
    (root / "game.js").write_bytes(b"working\n")
    (root / "new file.txt").write_bytes(b"one\ntwo\n")
    index = root / ".git/index"
    before = index.read_bytes(), index.stat().st_mtime_ns
    identifier = await register(client, root)
    response = await client.get(f"/api/v1/workspaces/{identifier}/git-changes")
    assert response.status_code == 200, response.text
    overview = response.json()
    assert_design_schema("WorkspaceGitChanges", overview)
    assert {(item["area"], item["path"]) for item in overview["files"]} == {
        ("staged", "game.js"),
        ("unstaged", "game.js"),
        ("untracked", "new file.txt"),
    }
    for area, removed, added in [("staged", "base", "staged"), ("unstaged", "staged", "working")]:
        preview = await client.get(
            f"/api/v1/workspaces/{identifier}/git-diff",
            params={"path": "game.js", "area": area, "revision": overview["revision"]},
        )
        assert preview.status_code == 200, preview.text
        assert_design_schema("FileChangePreview", preview.json())
        assert f"-{removed}\n" in preview.json()["diff"]
        assert f"+{added}\n" in preview.json()["diff"]
        indexed = await client.get(
            f"/api/v1/workspaces/{identifier}/git-diff",
            params={"path": "game.js", "area": area, "view": "full"},
        )
        assert [(r["kind"], r["content"]) for r in indexed.json()["page"]["rows"]] == [
            ("removed", removed),
            ("added", added),
        ]
    added = await client.get(
        f"/api/v1/workspaces/{identifier}/git-diff",
        params={"path": "new file.txt", "area": "untracked"},
    )
    assert added.status_code == 200, added.text
    assert added.json()["added_lines"] == 2 and added.json()["deleted_lines"] == 0
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before
    assert (root / "game.js").read_bytes() == b"working\n"


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
async def test_unborn_git_repository_includes_files_without_creating_an_index(
    client, tmp_path, object_format
):
    root = tmp_path / "new"
    root.mkdir()
    native(root, "init", f"--object-format={object_format}")
    (root / "new.txt").write_bytes(b"new\n")
    identifier = await register(client, root)
    response = await client.get(f"/api/v1/workspaces/{identifier}/git-changes")
    assert response.status_code == 200, response.text
    assert response.json()["head"] is None
    assert response.json()["files"][0]["area"] == "untracked"
    assert not (root / ".git/index").exists()
    native(root, "add", "new.txt")
    preview = await client.get(
        f"/api/v1/workspaces/{identifier}/git-diff",
        params={"path": "new.txt", "area": "staged"},
    )
    assert preview.status_code == 200, preview.text
    assert "+new\n" in preview.json()["diff"]


async def test_git_view_scopes_nested_workspace_and_rejects_unlisted_paths(client, tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    init_git(root)
    (root / "outside.txt").write_text("outside")
    nested = root / "inside"
    nested.mkdir()
    (nested / "visible.txt").write_text("before")
    native(root, "add", ".")
    native(root, "commit", "-m", "Base")
    (root / "outside.txt").write_text("private change")
    (nested / "visible.txt").write_text("after")
    identifier = await register(client, nested)
    response = await client.get(f"/api/v1/workspaces/{identifier}/git-changes")
    assert response.status_code == 200, response.text
    assert [item["path"] for item in response.json()["files"]] == ["visible.txt"]
    for path in ("../outside.txt", ".git/config", str(root / "outside.txt")):
        denied = await client.get(
            f"/api/v1/workspaces/{identifier}/git-diff",
            params={"path": path, "area": "unstaged"},
        )
        assert denied.status_code in (403, 422), denied.text


async def test_plain_folder_has_an_explicit_non_repository_state(client):
    with tempfile.TemporaryDirectory(prefix="zeek-plain-workspace-") as directory:
        root = Path(directory)
        assert root.is_absolute() and root.parent == Path(tempfile.gettempdir())
        identifier = await register(client, root)
        response = await client.get(f"/api/v1/workspaces/{identifier}/git-changes")
        assert response.status_code == 200, response.text
        assert response.json()["state"] == "not_repository"


async def test_git_pagination_rejects_changed_status(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    identifier = await register(client, root)
    native(root, "init")
    for name in ("a.txt", "b.txt"):
        (root / name).write_text(name)
    first = await client.get(f"/api/v1/workspaces/{identifier}/git-changes", params={"limit": 1})
    assert first.json()["next_offset"] == 1
    (root / "c.txt").write_text("new state")
    changed = await client.get(
        f"/api/v1/workspaces/{identifier}/git-changes",
        params={"limit": 1, "offset": 1, "revision": first.json()["revision"]},
    )
    assert changed.status_code == 409


async def test_git_view_respects_local_line_endings_and_repository_excludes(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    native(root, "config", "core.autocrlf", "true")
    (root / "file.txt").write_bytes(b"line\n")
    native(root, "add", ".")
    native(root, "commit", "-m", "Base")
    (root / "file.txt").write_bytes(b"line\r\n")
    (root / ".git/info/exclude").write_text("ignored.log\n")
    (root / "ignored.log").write_text("ignored")
    assert native(root, "diff", "--", "file.txt") == b""
    identifier = await register(client, root)
    response = await client.get(f"/api/v1/workspaces/{identifier}/git-changes")
    assert response.status_code == 200, response.text
    assert all(item["path"] != "ignored.log" for item in response.json()["files"])
    if response.json()["files"]:
        preview = await client.get(
            f"/api/v1/workspaces/{identifier}/git-diff",
            params={"path": "file.txt", "area": "unstaged"},
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["diff"] == ""


async def test_git_preview_does_not_follow_a_link_outside_the_workspace(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    native(root, "init")
    outside = tmp_path / "private.txt"
    outside.write_text("private data")
    try:
        os.symlink(outside, root / "linked.txt")
    except OSError:
        pytest.skip("File symlinks are unavailable on this host")
    identifier = await register(client, root)
    response = await client.get(
        f"/api/v1/workspaces/{identifier}/git-diff",
        params={"path": "linked.txt", "area": "untracked"},
    )
    assert response.status_code == 403
    assert "private data" not in response.text


async def task(app, client, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    response, _ = await create_session(client, root)
    await finish_copy(app)
    session = response.json()
    accepted = await app.state.runs.create_turn(
        session["id"],
        TurnCreate(input=UserInput(content_blocks=[{"type": "text", "text": "Edit files"}])),
        "turn",
    )
    return root, session, accepted.body["run_id"]


async def saved_file(client, session, value, key):
    response = await client.post(
        "/api/v1/artifacts",
        files={"file": ("game.js", value, "text/plain")},
        data={"purpose": "evidence", "session_id": session["id"]},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def record_effect(
    app, session, run_id, identifier, before, after, *, candidate=False, **overrides
):
    def state(artifact):
        return (
            {
                "kind": "file",
                "digest": artifact["digest"],
                "byte_length": artifact["byte_length"],
                "executable": False,
            }
            if artifact
            else None
        )

    value = Operation(
        id=identifier,
        created_at=utc_now(),
        updated_at=utc_now(),
        run_id=run_id,
        job_id=None,
        generation=1,
        action_digest="sha256:" + "f" * 64,
        normalized_action={
            "tool": "write_file",
            **({"task_candidate": True} if candidate else {}),
            "changes": [
                {"path": "game.js", "before_state": state(before), "after_state": state(after)}
            ],
        },
        target={"path": "game.js"},
        execution_context={"mode": "trusted_local", "working_copy_id": session["working_copy_id"]},
        status="succeeded",
        result={
            "before_file_artifact_id": before["id"] if before else None,
            "after_file_artifact_id": after["id"] if after else None,
        },
    ).model_copy(update=overrides)
    async with app.state.connections.business.transaction() as transaction:
        await transaction.connection.execute(
            insert(operations).values(
                id=value.id,
                version=value.version,
                owner_key=run_id,
                logical_key=value.id,
                run_id=run_id,
                job_id=None,
                status=value.status,
                snapshot_json=value.model_dump(mode="json"),
            )
        )


async def test_delivered_diff_uses_only_the_named_receipt_even_after_later_writes(
    app, client, tmp_path
):
    from zeekagent.adapters.storage.internal.persistence.run_repository import save_run
    from zeekagent.domain.runs import PhaseSummary

    _, session, run_id = await task(app, client, tmp_path)
    first = await saved_file(client, session, b"first delivery\n", "first")
    later = await saved_file(client, session, b"later edit\n", "later")
    await record_effect(app, session, run_id, "first-write", None, first)
    current = await app.state.runs.get(run_id)
    overview = (await client.get(f"/api/v1/runs/{run_id}/changes")).json()
    phase = PhaseSummary(
        phase="response",
        status="completed",
        details={
            "delivery": {"final_message_id": "first-answer", "files": overview["files"]},
        },
    )
    async with app.state.connections.business.transaction() as transaction:
        await save_run(transaction, current.model_copy(update={"phases": [phase]}))
    await record_effect(app, session, run_id, "later-write", first, later)
    url = f"/api/v1/runs/{run_id}/change-diff"
    old = await client.get(url, params={"path": "game.js", "delivery_message_id": "first-answer"})
    assert old.status_code == 200, old.text
    assert "+first delivery" in old.json()["diff"] and "later edit" not in old.json()["diff"]
    assert old.json()["after_artifact_id"] == first["id"]
    assert "+later edit" in (await client.get(url, params={"path": "game.js"})).json()["diff"]
    for message_id, path in (("other-answer", "game.js"), ("first-answer", "absent.js")):
        missing = await client.get(url, params={"path": path, "delivery_message_id": message_id})
        assert missing.status_code == 404
    mixed = await client.get(
        url,
        params={
            "path": "game.js",
            "delivery_message_id": "first-answer",
            "revision": overview["revision"],
        },
    )
    assert mixed.status_code == 422


async def test_task_view_coalesces_confirmed_writes_and_uses_recorded_bytes(app, client, tmp_path):
    root, session, run_id = await task(app, client, tmp_path)
    first = await saved_file(client, session, b"first\n", "first")
    last = await saved_file(client, session, b"last\nextra\n", "last")
    await record_effect(app, session, run_id, "effect-1", None, first)
    await record_effect(app, session, run_id, "effect-2", first, last)
    await record_effect(app, session, run_id, "effect-3", last, first, status="unknown")
    (root / "game.js").write_text("later manual edit")
    response = await client.get(f"/api/v1/runs/{run_id}/changes")
    assert response.status_code == 200, response.text
    result = response.json()
    assert_design_schema("RunChanges", result)
    assert result["unknown_operations"] == 1
    assert len(result["files"]) == 1
    assert result["files"][0]["added_lines"] == 2
    preview = await client.get(f"/api/v1/runs/{run_id}/change-diff", params={"path": "game.js"})
    assert preview.status_code == 200, preview.text
    assert "+last\n+extra\n" in preview.json()["diff"]
    assert "later manual edit" not in preview.text


async def test_candidate_writes_do_not_break_the_official_publication_line_counts(
    app, client, tmp_path
):
    _, session, run_id = await task(app, client, tmp_path)
    draft = await saved_file(client, session, b"draft\n", "candidate-draft")
    final = await saved_file(client, session, b"first\nsecond\n", "published-final")
    await record_effect(app, session, run_id, "candidate-1", None, draft, candidate=True)
    await record_effect(app, session, run_id, "candidate-2", draft, final, candidate=True)
    pending = await client.get(f"/api/v1/runs/{run_id}/changes")
    assert pending.json()["files"] == []
    await record_effect(app, session, run_id, "publication", None, final)
    response = await client.get(f"/api/v1/runs/{run_id}/changes")
    assert response.status_code == 200, response.text
    (file,) = response.json()["files"]
    assert file["continuous"] is True
    assert (file["added_lines"], file["deleted_lines"]) == (2, 0)
    preview = await client.get(f"/api/v1/runs/{run_id}/change-diff", params={"path": "game.js"})
    assert "+first\n+second\n" in preview.json()["diff"]


@pytest.mark.parametrize(
    "boundary", ["matching", "changed_endpoint", "unknown_effect", "invalid_path"]
)
async def test_legacy_delivery_line_counts_repair_only_the_unchanged_confirmed_endpoints(
    app, client, tmp_path, boundary
):
    from zeekagent.adapters.engines.langgraph.agent.internal.application import delivery_line_stats
    from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
    from zeekagent.domain.runs import PhaseSummary

    root, session, run_id = await task(app, client, tmp_path)
    final = await saved_file(client, session, b"first\nsecond\n", "legacy-final")
    await record_effect(app, session, run_id, "publication", None, final)
    if boundary == "unknown_effect":
        await record_effect(app, session, run_id, "unknown", final, None, status="unknown")
    legacy_file = {
        "path": "game.js",
        "kind": "add",
        "continuous": False,
        "before_hash": None,
        "after_hash": final["digest"],
        "before_artifact_id": None,
        "after_artifact_id": final["id"],
        "line_stats_unavailable": "intervening_changes",
    }
    if boundary == "changed_endpoint":
        legacy_file["after_hash"] = "sha256:" + "f" * 64
    if boundary == "invalid_path":
        legacy_file["path"] = ["game.js"]
    original = (await app.state.runs.get(run_id)).model_copy(
        update={
            "phases": [
                PhaseSummary(
                    phase="response",
                    status="completed",
                    details={"delivery": {"files": [legacy_file]}},
                )
            ]
        }
    )
    (root / "game.js").write_text("later\nmanual\ncontent\n")
    projected = await delivery_line_stats.enrich_run(
        ArtifactService(app.state.connections.business, app.state.settings), original
    )
    (file,) = projected.phases[0].details["delivery"]["files"]
    if boundary == "matching":
        assert (file["added_lines"], file["deleted_lines"]) == (2, 0)
        assert "line_stats_unavailable" not in file
    else:
        assert file["line_stats_unavailable"] == "intervening_changes"
        assert "added_lines" not in file and "deleted_lines" not in file
    assert original.phases[0].details["delivery"]["files"][0] == legacy_file
    assert projected.version == original.version


async def test_task_diff_reports_intervening_edits_instead_of_attributing_them(
    app, client, tmp_path
):
    _, session, run_id = await task(app, client, tmp_path)
    a = await saved_file(client, session, b"a\n", "a")
    b = await saved_file(client, session, b"b\n", "b")
    c = await saved_file(client, session, b"c\n", "c")
    await record_effect(app, session, run_id, "effect-1", a, b)
    await record_effect(app, session, run_id, "effect-2", c, a)
    response = await client.get(f"/api/v1/runs/{run_id}/change-diff", params={"path": "game.js"})
    assert response.status_code == 200, response.text
    assert response.json()["omitted_reason"] == "intervening_changes"
    assert response.json()["diff"] == ""


@pytest.mark.parametrize("missing_snapshot", [False, True])
async def test_task_preview_explains_binary_or_missing_bytes(
    app, client, tmp_path, missing_snapshot
):
    _, session, run_id = await task(app, client, tmp_path)
    saved = await saved_file(client, session, b"\x00binary data", "binary")
    await record_effect(
        app,
        session,
        run_id,
        "effect-binary",
        None,
        saved,
        **({"result": {}} if missing_snapshot else {}),
    )
    response = await client.get(f"/api/v1/runs/{run_id}/change-diff", params={"path": "game.js"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert_design_schema("FileChangePreview", result)
    assert result["omitted_reason"] == ("snapshot_unavailable" if missing_snapshot else "binary")
    assert result["diff"] == ""
    assert result["binary"] is not missing_snapshot


async def test_task_view_does_not_expose_private_candidate_changes(app, client, tmp_path):
    _, session, run_id = await task(app, client, tmp_path)
    saved = await saved_file(client, session, b"candidate only", "candidate")
    candidate = {**session, "working_copy_id": "private-candidate"}
    await record_effect(app, candidate, run_id, "candidate-write", None, saved)
    response = await client.get(f"/api/v1/runs/{run_id}/changes")
    assert response.status_code == 200, response.text
    assert response.json()["files"] == []
    preview = await client.get(f"/api/v1/runs/{run_id}/change-diff", params={"path": "game.js"})
    assert preview.status_code == 404
    assert "candidate only" not in preview.text
