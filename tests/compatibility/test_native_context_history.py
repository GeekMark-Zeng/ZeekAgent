"""Only offline synthetic profiles are modified to reproduce imported history shapes."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    provider,
    resource,
)
from tests.compatibility.test_native_manual_context import (
    compress,
    exchange,
    follow,
    prepare,
    summary_call,
)
from tests.compatibility.test_native_runtime import FINAL, messages, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service executable."
)


def encoded(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def legacy_summary(profile, db, session, name, records, phrase, *, segment=None, actor=None):
    selected = [
        {"id": row["id"], "version": row["version"], "digest": row["content_digest"]}
        for row in records
    ]
    payload = encoded(
        {
            "sources": selected,
            "message": {"type": "human", "data": {"content": phrase}},
            **(segment or {}),
        }
    )
    identity = digest(payload)
    (profile / "blobs").mkdir(exist_ok=True)
    (profile / "blobs" / identity[7:]).write_bytes(payload)
    stamp = records[0]["created_at"]
    meta = {
        "id": name,
        "version": 1,
        "created_at": stamp,
        "updated_at": stamp,
        "origin": {"kind": "context", "purpose": "summary", "session_id": session, **(actor or {})},
        "status": "ready",
        "digest": identity,
        "byte_length": len(payload),
        "media_type": "application/json",
        "content_url": f"/api/v1/artifacts/{name}/content",
    }
    record = {
        "session_id": session,
        "context_epoch": 0,
        "artifact_id": name,
        "artifact_digest": identity,
        "kind": "automatic" if segment else "manual",
        "sources": selected,
    }
    db.execute("INSERT INTO zeek_artifacts VALUES(?,?)", (name, json.dumps(meta)))
    db.execute(
        "INSERT INTO zeek_context_summaries VALUES(?,?,0,?,?,?,?)",
        (name, session, record["kind"], int(not segment), stamp, json.dumps(record)),
    )


@pytest.mark.parametrize("change", ["run", "missing_actor", "document", "unknown_format"])
def test_imported_segments_require_the_original_actor_and_document(tmp_path, change):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, context = prepare(client, endpoint)
            history = messages(client, first)
        session = first["session"]["id"]
        count = len(calls)
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            invocation = context["invocation_id"]
            (run,) = db.execute(
                "SELECT run_id FROM zeek_invocations WHERE id=?", (invocation,)
            ).fetchone()
            assert run != first["run"]["run_id"]
            actor = {"invocation_id": invocation, "run_id": run}
            document = {
                "narrative": "Earlier decision",
                "facts": [],
                "constraints": [],
                "open_tasks": [],
            }
            phrase = "Historical data. " + encoded(document).decode()
            segment = {
                "format": "zeek.context-segment/1",
                "original_input_tokens": 1200,
                "document": document,
            }
            if change == "run":
                actor["run_id"] = first["run"]["run_id"]
            elif change == "missing_actor":
                actor.clear()
            elif change == "document":
                document["narrative"] = "Unreported change"
            else:
                segment["format"] = "unknown"
            legacy_summary(
                directory, db, session, "segment", history[:2], phrase, segment=segment, actor=actor
            )
        with native_client(directory) as client:
            window = client.get(API + path + "/context/window")
            if change == "run":
                assert window.status_code == 412
            else:
                projected = window.raise_for_status().json()
                assert projected["status"] == "unavailable"
                assert projected["diagnostics"][0]["code"] == "context_projection_unavailable"
            assert len(calls) == count


def test_multiple_imported_summaries_reuse_only_current_disjoint_sources(tmp_path):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, _ = prepare(client, endpoint)
            follow(client, path, "Most recent question")
            history = messages(client, first)
        session = first["session"]["id"]
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            legacy_summary(directory, db, session, "summary_early", history[:2], "Earlier choice")
            legacy_summary(directory, db, session, "summary_next", history[2:4], "Second choice")
            legacy_summary(
                directory,
                db,
                session,
                "summary_wrong",
                [{**history[2], "version": 2}],
                "Superseded",
            )
        with native_client(directory) as client:
            follow(client, path, "What changed?")
            projected = calls[-1][2]["messages"]
            assert "Earlier choice" in str(projected) and "Second choice" in str(projected)
            assert "Superseded" not in str(projected)
            users = [m for m in projected if m["role"] == "user"]
            assert "Most recent question" in str(users)
            assert "Recent report" not in str(users)
            assert "What changed?" in str(users)
            assert not any(summary_call(req) for _, _, req in calls)


@pytest.mark.parametrize("contiguous", [True, False])
def test_history_replaces_only_a_contiguous_summary_in_its_original_position(tmp_path, contiguous):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, _ = prepare(client, endpoint)
            follow(client, path, "Most recent update")
            history = messages(client, first)
        records = history[2:4] if contiguous else [history[0], history[2]]
        session = first["session"]["id"]
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            legacy_summary(directory, db, session, "middle", records, "Middle summary")
        with native_client(directory) as client:
            follow(client, path, "What changed?")
            projected = calls[-1][2]["messages"]
            users = [m for m in projected if m["role"] == "user"]
            if contiguous:
                text = str(projected)
                assert text.index("Original station question") < text.index("Middle summary")
                assert text.index("Middle summary") < text.index("Most recent update")
                assert "Recent report" not in str(users)
            else:
                assert "Middle summary" not in str(projected)
                assert "Original station question" in str(users) and "Recent report" in str(users)


def append_history(db, anchor, role, name, blocks):
    data = encoded(blocks)
    checksum = digest(data)
    item = {
        **anchor,
        "id": name,
        "role": role,
        "content_digest": checksum,
        "content_blocks": blocks,
        "version": 1,
    }
    db.execute(
        "INSERT INTO zeek_messages(id,version,created_at,updated_at,owner_session_id,turn_id,role,"
        "content_json,content_digest,status,source_ids) VALUES(?,1,?,?,?,?,?,?,?,'completed','[]')",
        (
            name,
            anchor["created_at"],
            anchor["updated_at"],
            anchor["session_id"],
            anchor["turn_id"],
            role,
            data.decode(),
            checksum,
        ),
    )
    db.execute(
        "INSERT INTO zeek_message_versions(message_id,version,snapshot_json) VALUES(?,1,?)",
        (name, encoded(item).decode()),
    )
    db.execute(
        "INSERT INTO zeek_session_messages(session_id,ordinal,message_id) "
        "SELECT ?,max(ordinal)+1,? FROM zeek_session_messages WHERE session_id=?",
        (anchor["session_id"], name, anchor["session_id"]),
    )


def test_an_unresolved_call_is_excluded_without_losing_a_later_complete_group(tmp_path):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, context = prepare(client, endpoint)
            anchor = messages(client, first)[0]
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            pending = {
                "type": "tool_call",
                "tool_call_id": "pending",
                "tool_name": "read_file",
                "data": {"file": "absent"},
            }
            append_history(db, anchor, "assistant", "pending_msg", [pending])
            append_history(
                db, anchor, "assistant", "proposal_msg", [{**pending, "tool_call_id": "settled"}]
            )
            append_history(
                db,
                anchor,
                "tool",
                "reply_msg",
                [
                    {"type": "tool_result", "tool_call_id": "settled", "text": "Historical result"},
                ],
            )
            append_history(
                db,
                anchor,
                "assistant",
                "retained_media",
                [
                    {
                        "type": "image",
                        "artifact_id": "quoted_ref",
                        "data": {"base64": "forbidden-bytes"},
                    },
                ],
            )
        with native_client(directory) as client:
            preview = compress(client, path, context)["preview"]
            selected = preview["source_message_ids"]
            assert "pending_msg" not in selected
            assert {"proposal_msg", "reply_msg", "retained_media"} <= set(selected)
            quoted = str(calls[-1][2]["messages"])
            assert "pending_msg" not in quoted and "forbidden-bytes" not in quoted
            assert "quoted_ref" in quoted and "Historical result" in quoted
            assert {m["role"] for m in calls[-1][2]["messages"]} <= {"system", "user"}
            applied = compress(client, path, context, preview)
            assert "pending_msg" in applied["context"]["message_ids"]
            window = resource(client, path + "/context/window")
            assert any(d["code"] == "context_summary_reused" for d in window["diagnostics"])


def test_idle_window_reloads_current_capacity_and_policy_without_a_model_call(tmp_path):
    directory = tmp_path / "native"
    with local_model(route(exchange)) as (endpoint, calls), native_client(directory) as client:
        model = provider(client, endpoint)
        first = begin(client, "Keep the measured input separate.")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        count = len(calls)
        profile = model["definition"]["model_profiles"][0]
        profile.update(context_window_tokens=100000, max_output_tokens=10000)
        client.patch(
            API + "/providers/" + model["id"],
            headers={"If-Match": f'"{model["version"]}"'},
            json={"definition": model["definition"]},
        ).raise_for_status()
        settings = client.get(API + "/service/settings").raise_for_status()
        client.patch(
            API + "/service/settings",
            json={"context": {"automatic_compression": False}},
            headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "context-settings"},
        ).raise_for_status()
        measured = resource(client, "/sessions/" + first["session"]["id"] + "/context/window")
        assert measured["input_capacity_tokens"] == 90000
        assert measured["automatic_compression"] is False
        assert len(calls) == count


def test_preview_cannot_be_applied_to_mutated_pinned_message_bytes(tmp_path):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, _, context = prepare(client, endpoint)
            preview = compress(client, path, context)["preview"]
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            db.execute(
                "UPDATE zeek_message_versions SET snapshot_json=json_set(snapshot_json,"
                "'$.content_blocks[0].text','Unexpected data') WHERE message_id=?",
                (preview["source_message_ids"][0],),
            )
        with native_client(directory) as client:
            rejected = compress(client, path, context, preview, status=412)
            assert rejected["error"]["code"] == "version_conflict"
            assert sum(summary_call(req) for _, _, req in calls) == 1


def test_mismatched_tool_name_does_not_close_a_proposal_for_compression(tmp_path):
    directory = tmp_path / "synthetic"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, context = prepare(client, endpoint)
            anchor = messages(client, first)[0]
        with closing(sqlite3.connect(directory / "native.sqlite3")) as db, db:
            append_history(
                db,
                anchor,
                "assistant",
                "proposed",
                [
                    {
                        "type": "tool_call",
                        "tool_call_id": "first",
                        "tool_name": "write_file",
                        "data": {},
                    },
                ],
            )
            append_history(
                db,
                anchor,
                "tool",
                "different",
                [
                    {
                        "type": "tool_result",
                        "tool_call_id": "first",
                        "tool_name": "read_file",
                        "text": "wrong binding",
                    },
                ],
            )
        with native_client(directory) as client:
            preview = compress(client, path, context)["preview"]
            assert not {"proposed", "different"}.intersection(preview["source_message_ids"])
            assert "wrong binding" not in str(calls[-1][2]["messages"])
