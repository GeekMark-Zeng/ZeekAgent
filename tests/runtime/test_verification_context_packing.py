"""Oversized review bundles keep complete small patches without implying a full pass."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_verification_delta import trees
from zeekagent.adapters.engines.langgraph.verification import (
    verification_delta as verification_delta,
)
from zeekagent.config import AppSettings


async def packed_context(tmp_path, monkeypatch):
    store, before, after = trees(
        tmp_path / "blobs",
        {},
        {
            "entry.js": b"start(actualController);\n" * 30,
            "large.js": b"large source line\n" * 4000,
            "small.js": b"assert(actualBehavior);\n" * 30,
        },
    )
    monkeypatch.setattr(
        verification_delta.PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after])
    )
    publish = AsyncMock(return_value=SimpleNamespace(id="full-delta", digest="artifact-digest"))
    monkeypatch.setattr(verification_delta, "publish_context_artifact", publish)
    parent = SimpleNamespace(
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        journal=SimpleNamespace(database=None),
        settings=AppSettings(data_dir=tmp_path / "state"),
        run=None,
        observer=SimpleNamespace(invocation_id="review-owner"),
    )
    current = {"snapshot_id": "after", "digest": "b", "capture_config_digest": "policy"}
    encoded = await verification_delta.review_context(
        parent,
        {"snapshot_id": "before", "digest": "a", "capture_config_digest": "policy"},
        current,
        max_inline_chars=8000,
    )
    return encoded, current, json.loads(publish.call_args.args[4].decode())


async def test_oversized_bundle_retains_complete_small_sources_and_all_missing_paths(
    tmp_path, monkeypatch
):
    encoded, current, full = await packed_context(tmp_path, monkeypatch)
    value = json.loads(encoded)
    assert len(encoded) <= 8000
    assert value["review_plan"]["full_source_paths"] == ["entry.js", "small.js"]
    entries = {entry["path"]: entry for entry in value["delta"]["files"]}
    assert set(entries) == {"entry.js", "large.js", "small.js"}
    for path in ("entry.js", "small.js"):
        assert entries[path]["patch"] == next(
            entry["patch"] for entry in full["delta"]["files"] if entry["path"] == path
        )
        assert "omitted_reason" not in entries[path]
    assert entries["large.js"]["omitted_reason"] == "artifact_patch"
    assert "patch" not in entries["large.js"]
    assert value["delta"]["complete"] is False
    assert value["previous_report_is_current_pass"] is False
    assert verification_delta.review_evidence(value, current) == (
        ["entry.js", "small.js"],
        ("full-delta", "artifact-digest", value["details_characters"]),
    )


@pytest.mark.parametrize("invalid", ["snapshot", "unlisted", "omitted"])
async def test_partial_bundle_counts_only_matching_complete_admitted_patches(
    tmp_path, monkeypatch, invalid
):
    encoded, current, _ = await packed_context(tmp_path, monkeypatch)
    value = json.loads(encoded)
    assert verification_delta.review_evidence(value, current)[0] == ["entry.js", "small.js"]
    if invalid == "snapshot":
        value["after"]["digest"] = "stale"
        assert verification_delta.review_evidence(value, current) == ([], None)
    else:
        if invalid == "unlisted":
            value["inline_patch_paths"].remove("small.js")
        else:
            value["delta"]["files"][-1]["omitted_reason"] = "patch_budget"
        assert verification_delta.review_evidence(value, current)[0] == ["entry.js"]
