"""Atomic edit schemas and file limits preserve the existing conflict protections."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import BatchedEditFileInput
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.file_writes import FileWrites
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl
from zeekagent.modules.storage.internal.persistence.blobs import BlobStore, content_digest
from zeekagent.modules.storage.internal.persistence.file_snapshots import SnapshotContentStore


@pytest.fixture
def writes(tmp_path):
    root = tmp_path / "copy"
    root.mkdir()
    (root / "file.txt").write_text("one one", encoding="utf-8")
    store = SnapshotContentStore(BlobStore(tmp_path / "blobs", max_bytes=1024))
    return FileWrites(ReadOnlyFiles(root, max_file_bytes=16), store)


def arguments(**values):
    return {
        "path": "file.txt",
        "expected_digest": content_digest(b"one one"),
        **values,
    }


@pytest.mark.parametrize(
    "values",
    [
        {"edits": []},
        {"edits": [{"old_text": "one", "new_text": "two"}], "old_text": "one", "new_text": "two"},
        {"edits": [{"old_text": "one", "new_text": "two"}], "replace_all": True},
        {"old_text": "one"},
    ],
)
def test_edit_input_rejects_missing_or_ambiguous_forms(values):
    with pytest.raises(ValidationError):
        BatchedEditFileInput.model_validate(arguments(**values))


def test_batch_requires_explicit_all_matches_and_roundtrips_validated_input(writes):
    request = BatchedEditFileInput.model_validate(
        arguments(edits=[{"old_text": "one", "new_text": "two", "replace_all": True}])
    )
    restored = BatchedEditFileInput.model_validate(request.model_dump())
    control = CaptureControl(10)
    prepared = writes.prepare("edit_file", restored.model_dump(), control)
    writes.check(prepared, control)
    writes.apply(prepared, control)
    assert (writes.files.root / "file.txt").read_bytes() == b"two two"


def test_batch_rejects_ambiguous_match_without_changing_file(writes):
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            arguments(edits=[{"old_text": "one", "new_text": "two"}]),
            CaptureControl(10),
        )
    assert failure.value.code == ErrorCode.MERGE_CONFLICT
    assert failure.value.details == {
        "reason": "edit_match_conflict",
        "edit_index": 1,
        "matches": 2,
        "file_changed": False,
    }
    assert (writes.files.root / "file.txt").read_bytes() == b"one one"


def test_ambiguous_edit_reports_match_positions_without_returning_file_contents(writes):
    original = b"secret\nsecret"
    (writes.files.root / "file.txt").write_bytes(original)
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            {
                **arguments(edits=[{"old_text": "secret", "new_text": "safe"}]),
                "expected_digest": content_digest(original),
            },
            CaptureControl(10),
        )
    assert "line:column" in failure.value.message
    assert "1:1, 2:1" in failure.value.message
    assert "surrounding text" in failure.value.message
    assert "secret" not in failure.value.message
    assert (writes.files.root / "file.txt").read_bytes() == original


def test_match_position_feedback_is_bounded_for_many_occurrences(writes):
    original = b"a\na\na\na\na\na\na\na"
    (writes.files.root / "file.txt").write_bytes(original)
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            {
                **arguments(edits=[{"old_text": "a", "new_text": "b"}]),
                "expected_digest": content_digest(original),
            },
            CaptureControl(10),
        )
    assert "matches 8 locations" in failure.value.message
    assert "1:1, 2:1, 3:1, 4:1, 5:1" in failure.value.message
    assert "6:1" not in failure.value.message
    assert "first 5" in failure.value.message
    assert (writes.files.root / "file.txt").read_bytes() == original


def test_missing_later_match_explains_in_memory_edit_order_and_retains_original(writes):
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            arguments(
                edits=[
                    {"old_text": "one one", "new_text": "new"},
                    {"old_text": "one", "new_text": "two"},
                ]
            ),
            CaptureControl(10),
        )
    assert "Edit 2 matches 0 locations" in failure.value.message
    assert "earlier edits in memory" in failure.value.message
    assert "expected_digest is unchanged" in failure.value.message
    assert (writes.files.root / "file.txt").read_bytes() == b"one one"


def test_mismatched_indentation_reports_exact_line_without_rewriting_or_exposing_source(writes):
    path = writes.files.root / "file.txt"
    original = b"hide\n    a\n  b\n"
    path.write_bytes(original)
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            {
                **arguments(edits=[{"old_text": "  a\nb\n", "new_text": "changed"}]),
                "expected_digest": content_digest(original),
            },
            CaptureControl(10),
        )
    assert failure.value.code == ErrorCode.MERGE_CONFLICT
    assert "line 2" in failure.value.message and "4 spaces" in failure.value.message
    assert "hide" not in failure.value.message
    assert path.read_bytes() == original


def test_intermediate_edit_is_checked_against_utf8_byte_limit(writes):
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "edit_file",
            arguments(
                edits=[
                    {"old_text": "one", "new_text": "\u00e9" * 5, "replace_all": True},
                    {"old_text": "\u00e9" * 5, "new_text": "small", "replace_all": True},
                ]
            ),
            CaptureControl(10),
        )
    assert failure.value.code == ErrorCode.CAPACITY_EXCEEDED
    assert failure.value.details["edit_index"] == 1
    assert (writes.files.root / "file.txt").read_bytes() == b"one one"


def test_change_after_batch_preparation_still_fails_compare_and_swap(writes):
    control = CaptureControl(10)
    prepared = writes.prepare(
        "edit_file",
        arguments(edits=[{"old_text": "one", "new_text": "two", "replace_all": True}]),
        control,
    )
    (writes.files.root / "file.txt").write_bytes(b"user edit")
    with pytest.raises(ServiceError) as failure:
        writes.check(prepared, control)
    assert failure.value.code == ErrorCode.MERGE_CONFLICT
    assert (writes.files.root / "file.txt").read_bytes() == b"user edit"


@pytest.mark.parametrize(
    "digest,reason",
    [(None, "file_already_exists"), (content_digest(b"old version"), "file_digest_conflict")],
)
def test_create_only_and_stale_overwrite_return_distinct_actionable_conflicts(
    writes, digest, reason
):
    with pytest.raises(ServiceError) as failure:
        writes.prepare(
            "write_file",
            {"path": "file.txt", "content": "replace", "expected_digest": digest},
            CaptureControl(10),
        )
    assert failure.value.code == ErrorCode.MERGE_CONFLICT
    assert failure.value.details == {"reason": reason, "file_changed": False}
    assert (writes.files.root / "file.txt").read_bytes() == b"one one"
