"""Review input compares immutable versions and never hides unsupported coverage."""

import pytest

from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.domain.file_snapshots import FileManifest


def trees(tmp_path, before, after):
    store = SnapshotContentStore(BlobStore(tmp_path, 1024 * 1024))
    return store, *(
        FileManifest(files=tuple(store.put_file(path, data) for path, data in files.items()))
        for files in (before, after)
    )


def test_starting_scope_needs_a_real_directory_without_captured_descendants(tmp_path):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
        initial_subtrees,
    )

    _, baseline, _ = trees(tmp_path, {"Lib/code.py": b"original"}, {})
    manifest = FileManifest(
        files=baseline.files,
        directories=("lib", "docs", "docs/empty", "new", "untouched"),
    )
    changed = ["docs/a.txt", "absent/foo", "lib/doc", "new/guide.md", "top-level"]
    assert initial_subtrees(manifest, changed) == (["new"], ["absent"])


@pytest.mark.parametrize("policy, kind", [("different", "subtree"), ("original", "file")])
def test_starting_observation_requires_same_capture_policy_and_subtree_scope(policy, kind):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_start

    before = {"capture_config_digest": "original", "snapshot_id": "s0", "digest": "tree"}
    current = {"capture_config_digest": policy, "snapshot_id": "s1", "digest": "fixed"}
    read = [{"kind": kind, "path": "new"}]
    assert review_start(before, current, ["new", "other"], read) is None


def test_delta_uses_previous_review_version_and_keeps_additions_and_deletions(tmp_path):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import build_delta

    store, before, after = trees(
        tmp_path,
        {"game.js": b"old guard\n", "stable.js": b"accepted\n", "removed.js": b"old api\n"},
        {"game.js": b"new guard\n", "stable.js": b"accepted\n", "new.js": b"new test\n"},
    )
    result = build_delta(store, before, after)
    assert [entry["path"] for entry in result["files"]] == ["game.js", "new.js", "removed.js"]
    assert [entry["status"] for entry in result["files"]] == ["modified", "added", "deleted"]
    assert "-old guard" in result["files"][0]["patch"]
    assert "+new guard" in result["files"][0]["patch"]
    assert "-old api" in result["files"][2]["patch"]
    assert result["complete"] is True


@pytest.mark.parametrize("data", [b"\x00\x01binary", b"\xff\xfebinary"])
def test_binary_delta_is_explicitly_unreviewed(tmp_path, data):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import build_delta

    store, before, after = trees(tmp_path, {}, {"asset.bin": data})
    result = build_delta(store, before, after)
    assert result["complete"] is False
    assert result["files"][0]["omitted_reason"] == "binary_or_non_utf8"
    assert result["files"][0]["after"]["byte_length"] == len(data)


def test_large_delta_preserves_file_inventory_and_marks_every_unshown_patch(tmp_path):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import build_delta

    store, before, after = trees(tmp_path, {}, {"a.txt": b"a" * 500, "b.txt": b"b" * 500})
    result = build_delta(store, before, after, max_patch_chars=80)
    assert result["complete"] is False
    assert [entry["path"] for entry in result["files"]] == ["a.txt", "b.txt"]
    assert all(entry["omitted_reason"] == "patch_budget" for entry in result["files"])
    assert sum(len(entry.get("patch", "")) for entry in result["files"]) <= 80


def test_mode_only_change_is_included_without_inventing_text_changes(tmp_path):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import build_delta

    store, before, after = trees(tmp_path, {"run.sh": b"echo ok\n"}, {"run.sh": b"echo ok\n"})
    after = FileManifest(files=(after.files[0].model_copy(update={"executable": True}),))
    result = build_delta(store, before, after)
    assert result["files"][0]["before"]["executable"] is False
    assert result["files"][0]["after"]["executable"] is True
    assert result["files"][0]["patch"] == ""
    assert result["complete"] is True


@pytest.mark.parametrize("invalid", ["snapshot", "preview", "incomplete", "report_only"])
def test_inline_source_evidence_rejects_other_versions_and_incomplete_payloads(invalid):
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_evidence

    snapshot = {"snapshot_id": "after", "digest": "digest", "capture_config_digest": "policy"}
    value = {
        "after": dict(snapshot),
        "delta": {"complete": True, "files": [{"path": "a.py", "patch": "+a = 1"}]},
    }
    assert review_evidence(value, snapshot) == (["a.py"], None)
    if invalid == "snapshot":
        value["after"]["digest"] = "another"
    elif invalid == "preview":
        value["preview_only"] = True
    elif invalid == "incomplete":
        value["delta"]["complete"] = False
    else:
        value["delta"]["files"] = []
    assert review_evidence(value, snapshot) == ([], None)


def test_static_scope_guidance_preserves_explicit_execution_requirements():
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
        evidence_instructions,
    )
    from zeekagent.domain.verification import VerificationCheck

    check = VerificationCheck(
        name="custom_lint",
        stage="lint",
        instructions="Run the configured linter and inspect the actual browser behavior.",
    )
    guidance = evidence_instructions(check, [], retained_context=True)
    assert "requiring a lint command, browser or other execution remain binding" in guidance
    assert "missing required evidence for those instructions must be blocked" in guidance
    assert "retained_process_ids in the service-provided contract context" in guidance


def test_missing_subtree_observation_is_limited_to_the_reviewers_grant():
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_start

    baseline = {"capture_config_digest": "original", "snapshot_id": "s0", "digest": "first"}
    paths = [{"kind": "file", "path": "other/x"}, {"kind": "subtree", "path": "new"}]
    fact = review_start(baseline, baseline, [], paths, ["new", "other"])
    assert fact["absent_from_capture"] == ["new"]
    assert "other" not in str(fact)
