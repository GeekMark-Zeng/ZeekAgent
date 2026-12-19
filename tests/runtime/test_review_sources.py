"""Only complete model observations support unchanged-source review reuse."""

import json

from tests.runtime.test_verification_delta import trees
from zeekagent.adapters.engines.langgraph.verification.verification_inspections import (
    inspected_paths,
)
from zeekagent.adapters.engines.runtime.verification.review_sources import observed_sources
from zeekagent.domain.resources import ContentBlock
from zeekagent.ports.api.blob_identity import content_digest


def observation(*, diagnostics=(), kind="observed"):
    return {
        "kind": kind,
        "message_sources": [{"id": "page", "version": 2, "digest": "sha256:page"}],
        "diagnostics": list(diagnostics),
    }


def test_a_preview_is_not_a_complete_source_observation():
    assert (
        observed_sources(
            [
                observation(
                    diagnostics=[{"code": "tool_output_preview", "details": {"message_id": "page"}}]
                )
            ]
        )
        == set()
    )


def test_an_untruncated_later_observation_can_restore_the_same_source_identity():
    assert observed_sources(
        [
            observation(
                diagnostics=[{"code": "tool_output_preview", "details": {"message_id": "page"}}]
            ),
            observation(),
        ]
    ) == {("page", 2, "sha256:page")}


def test_summary_provenance_and_prepared_context_do_not_prove_full_source_visibility():
    values = [observation(kind="prepared")]
    values.extend(
        observation(diagnostics=[{"code": code}])
        for code in (
            "context_compressed",
            "context_summary_reused",
            "context_manual_summary_applied",
        )
    )
    assert observed_sources(values) == set()


def tool_result(name, result):
    return ContentBlock(
        type="tool_result", tool_name=name, data={"status": "success"}, text=json.dumps(result)
    )


def test_inspection_only_credits_a_current_file_page_or_a_matching_search_passage(tmp_path):
    store, _, manifest = trees(
        tmp_path,
        {},
        {
            "empty": b"",
            "old": b"updated",
            "past-eof": b"text",
            "found": b"first\nsecond\n",
            "moved": b"second\nfirst\n",
            "binary": b"\x00\x01",
        },
    )
    digests = {entry.path: entry.digest for entry in manifest.files}
    blocks = [
        tool_result("read_file", {"path": "old", "digest": content_digest(b"old"), "text": "old"}),
        tool_result(
            "read_file",
            {"path": "past-eof", "digest": digests["past-eof"], "text": "", "total_lines": 1},
        ),
        tool_result(
            "read_file", {"path": "empty", "digest": digests["empty"], "text": "", "total_lines": 0}
        ),
        tool_result(
            "read_file",
            {
                "path": "binary",
                "digest": digests["binary"],
                "encoding": "base64",
                "content": "AAE=",
            },
        ),
        tool_result(
            "search_content",
            {
                "matches": [
                    {"path": path, "line_number": 2, "text": "second", "line_truncated": False}
                    for path in ("found", "moved")
                ]
            },
        ),
    ]
    assert inspected_paths(blocks, set(digests), manifest, store.blobs, {}, None) == {
        "empty",
        "found",
        "binary",
    }


def test_only_complete_authenticated_delta_pages_prove_the_patched_paths(tmp_path):
    store, _, manifest = trees(tmp_path, {}, {"release.txt": b"note"})
    snapshot = {
        "snapshot_id": "current",
        "digest": content_digest(manifest.canonical_bytes()),
        "capture_config_digest": "policy",
    }
    body = json.dumps(
        {
            "after": snapshot,
            "delta": {"complete": True, "files": [{"path": "release.txt", "patch": "+note"}]},
        }
    )
    artifact = ("patches", content_digest(body.encode()), len(body))

    def page(offset, text):
        return tool_result(
            "read_artifact",
            {
                "artifact_id": artifact[0],
                "digest": artifact[1],
                "total_chars": len(body),
                "offset": offset,
                "text": text,
            },
        )

    def observed(blocks):
        return inspected_paths(blocks, {"release.txt"}, manifest, store.blobs, snapshot, artifact)

    assert not observed([page(0, body[:30]), page(31, body[31:])])
    assert not observed([page(0, body.replace("note", "fake"))])
    assert observed([page(24, body[24:]), page(0, body[:30])]) == {"release.txt"}
