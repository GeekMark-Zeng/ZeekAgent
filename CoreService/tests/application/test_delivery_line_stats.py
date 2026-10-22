"""Line deltas reflect immutable endpoint content, including empty and unavailable files."""

import pytest

from tests.runtime.test_driver import execution as execution
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.delivery_line_stats import count_lines, enrich_files
from zeekagent.domain.artifacts import ArtifactUploadMetadata


@pytest.mark.parametrize(
    "before,after,added,deleted",
    [
        (b"", b"one\ntwo\n", 2, 0),
        (b"one\ntwo", b"", 0, 2),
        (b"", b"", 0, 0),
        (b"a\nb\nc\n", b"a\nnew\nextra\nc\n", 2, 1),
        (b"a\n", b"a", 1, 1),
        (b"a\r\nb\r\n", b"a\r\nc\r\n", 1, 1),
    ],
)
def test_text_line_counts(before, after, added, deleted):
    assert count_lines(before, after) == {"added_lines": added, "deleted_lines": deleted}


@pytest.mark.parametrize("data", [b"a\x00b", b"\xff\xfe"])
def test_binary_content_does_not_invent_zero_line_changes(data):
    result = count_lines(b"", data)
    assert result == {"line_stats_unavailable": "binary_or_non_utf8"}


@pytest.mark.parametrize(
    "change,reason",
    [
        ("missing", "snapshot_unavailable"),
        ("wrong_hash", "snapshot_unavailable"),
        ("intervening", "intervening_changes"),
    ],
)
async def test_unknown_or_discontinuous_snapshots_do_not_invent_line_counts(
    execution, change, reason
):
    runs, _, session, *_ = execution
    artifacts = ArtifactService(runs.database, runs.settings)
    saved = await artifacts.upload(
        b"one\ntwo\n",
        "text/plain",
        ArtifactUploadMetadata(purpose="evidence", session_id=session, filename="guide.md"),
        "line-stats",
    )
    file = {
        "path": "guide.md",
        "kind": "add",
        "after_artifact_id": saved.body["id"],
        "after_hash": saved.body["digest"],
    }
    if change == "missing":
        file["after_artifact_id"] = "missing"
    elif change == "wrong_hash":
        file["after_hash"] = "sha256:" + "f" * 64
    else:
        file["continuous"] = False
    (result,) = await enrich_files(artifacts, [file])
    assert result["line_stats_unavailable"] == reason
    assert "added_lines" not in result and "deleted_lines" not in result
    assert "line_stats_unavailable" not in file
