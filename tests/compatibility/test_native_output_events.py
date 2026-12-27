"""Durable process streams from isolated Windows commands and authenticated artifacts."""

import os

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_event_delivery import history, receive
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires Windows process isolation and the native service.",
)


def launch(client, project, endpoint, captured, script):
    project.mkdir()
    (project / "emit.py").write_text(script, encoding="utf-8")
    provider(client, endpoint, tools=True)
    accepted = begin(
        client, "Run emit.py and report its console output.", project, verification_strategy="goal"
    )
    run = resource(client, run_path(accepted), FINAL, seconds=25)
    assert run["status"] not in {"paused", "recovery_required"}, run.get("reason")
    assert len(captured) == 1, (run["status"], run.get("reason"))
    item = captured[0]
    assert item.get("new_process_started") is True and item.get("exit_code") == 0, item.get(
        "stderr"
    )
    process = resource(client, "/processes/" + item["process_id"])
    assert process["run_id"] == run["id"] and process["status"] == "exited"
    return run, process


def command(observed, reviews=None):
    def reply(body):
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            if reviews is not None:
                reviews.append(assignment(body))
            return response(
                tool="report_missing_evidence", reason="No test assertions were requested."
            )
        observations = _tool_messages(body)
        if not observations:
            return response(
                tool="run_validation",
                name="emit",
                program="python",
                argv=["-B", "emit.py"],
                input_paths=["emit.py"],
                timeout_seconds=12,
            )
        observed.extend(observations)
        return response("The console command finished.")

    return route(reply)


def test_status_references_the_original_command_attempt(tmp_path):
    captured = []
    with (
        local_model(command(captured)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        run, process = launch(client, tmp_path / "project", endpoint, captured, "pass\n")
        events = [e for _, e in history(client, run["id"])]
        status = [e for e in events if e["type"] == "process.status"]
        assert [e["payload"]["status"] for e in status] == ["running", "exited"]
        assert not [e for e in events if e["type"] == "process.output"]
        for event in status:
            assert_design_schema("ProcessStatusEvent", event)
            assert event["invocation_id"] == process["invocation_id"] and event["attempt_id"]
        assert status[0]["attempt_id"] == status[1]["attempt_id"]
        attempts = resource(client, "/runs/" + run["id"] + "/attempts")["items"]
        (original,) = [a for a in attempts if a["id"] == status[0]["attempt_id"]]
        assert original["kind"] == "tool" and original["invocation_id"] == process["invocation_id"]


def test_output_is_derived_from_the_committed_artifacts_and_replayed_exactly_once(tmp_path):
    streams = {
        "stdout": b"ready:\x20\xe6\xb8\xac\xe8\xa9\xa6\r\n",
        "stderr": b"diagnostic\x80\xff\n\xe2",
    }
    script = "import sys\n" + "".join(
        f"sys.{stream}.buffer.write({raw!r})\n" for stream, raw in streams.items()
    )
    captured = []
    profile = tmp_path / "native"
    with local_model(command(captured)) as (endpoint, calls):
        with native_client(profile) as client:
            run, process = launch(client, tmp_path / "project", endpoint, captured, script)
            recorded = history(client, run["id"])
            chunks = [(token, e) for token, e in recorded if e["type"] == "process.output"]
            assert len(chunks) == 2
            assert {e["payload"]["stream"] for _, e in chunks} == set(streams)
            for _, event in chunks:
                assert_design_schema("ProcessOutputEvent", event)
                assert event["invocation_id"] == process["invocation_id"] and event["attempt_id"]
                assert (
                    event["generation"] == run["generation"]
                    and event["session_id"] == run["session_id"]
                )
                output = event["payload"]
                stream = output["stream"]
                assert output["process_id"] == process["id"]
                assert output["output_offset"] == 0 and output["byte_length"] == len(
                    streams[stream]
                )
                assert output["text"] == streams[stream].decode("utf-8", errors="replace")
                assert output["artifact_id"] == process[stream + "_artifact_id"]
                raw = client.get(
                    API + "/artifacts/" + output["artifact_id"] + "/content"
                ).raise_for_status()
                assert raw.content == streams[stream]
        count = len(calls)
        with native_client(profile) as client:
            replay = history(client, run["id"], chunks[0][0])
            assert [e for _, e in replay if e["type"] == "process.output"] == [chunks[1][1]]
            assert len(calls) == count


def test_large_output_uses_contiguous_raw_byte_ranges_without_cloning_artifacts(tmp_path):
    captured = []
    raw = b"A" * 65535 + b"\xf0\x9f\x9a\x82\x00" + b"B" * 131102 + b"\r\n"
    script = (
        "import sys\nsys.stdout.buffer.write(b'A'*65535 + b'\\xf0\\x9f\\x9a\\x82\\x00'"
        " + b'B'*131102 + b'\\r\\n')\n"
    )
    with (
        local_model(command(captured)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        run, process = launch(client, tmp_path / "project", endpoint, captured, script)
        frames = [
            e["payload"] for _, e in history(client, run["id"]) if e["type"] == "process.output"
        ]
        assert len(frames) > 1
        cursor = 0
        for item in frames:
            assert (
                item["stream"] == "stdout" and item["artifact_id"] == process["stdout_artifact_id"]
            )
            assert item["output_offset"] == cursor and 0 < item["byte_length"] <= 65536
            end = cursor + item["byte_length"]
            actual = client.get(
                API + "/artifacts/" + item["artifact_id"] + "/content",
                headers={"Range": f"bytes={cursor}-{end - 1}"},
            )
            assert actual.status_code == 206 and actual.content == raw[cursor:end]
            assert item["text"] == actual.content.decode("utf-8")
            cursor = end
        assert cursor == len(raw)
        assert "".join(v["text"] for v in frames).encode() == raw
        page = resource(client, "/runs/" + run["id"] + "/artifacts")
        owned = {
            e["id"] for e in page["items"] if e.get("origin", {}).get("process_id") == process["id"]
        }
        assert owned == {process["stdout_artifact_id"], process["stderr_artifact_id"]}


def test_invalid_utf8_cannot_become_reusable_execution_proof(tmp_path):
    observed = []
    reviews = []
    script = "import sys\nsys.stdout.buffer.write(b'Claims success.\\xe2')\n"
    with (
        local_model(command(observed, reviews)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        run, process = launch(client, tmp_path / "project", endpoint, observed, script)
        assert run["status"] == "failed" and report(run)["status"] == "blocked"
        assert reviews and all(
            process["id"] not in str(r.get("current_execution", [])) for r in reviews
        )
        assert all("\ufffd" not in str(r.get("current_execution", [])) for r in reviews)


def test_global_stream_announces_the_artifact_without_its_text(tmp_path):
    captured = []
    with (
        local_model(command(captured)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        with client.stream("GET", API + "/events?exclude_deltas=true") as stream:
            run, process = launch(
                client, tmp_path / "project", endpoint, captured, "print('LOCAL_CONTENT_93')\n"
            )
            global_events = receive(
                stream, lambda row: row["type"] == "run.finished" and row["run_id"] == run["id"]
            )
        (frame,) = [event for _, event in global_events if event["type"] == "process.output"]
        assert_design_schema("ProcessOutputEvent", frame)
        assert frame["payload"]["artifact_id"] == process["stdout_artifact_id"]
        assert frame["payload"]["text_omitted"] and frame["payload"]["text"] == ""
        assert "LOCAL_CONTENT_93" not in str(frame)
        (local,) = [
            event for _, event in history(client, run["id"]) if event["type"] == "process.output"
        ]
        assert local["event_id"] == frame["event_id"]
        assert local["payload"]["text"].strip() == "LOCAL_CONTENT_93"


@pytest.mark.parametrize("patch", [{"archived": True}, {"permission_level": "workspace_full"}])
def test_a_retired_session_or_authorization_hides_past_output_on_replay(tmp_path, patch):
    captured = []
    with (
        local_model(command(captured)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        run, _ = launch(
            client, tmp_path / "project", endpoint, captured, "print('RETIRED_BODY_375')\n"
        )
        assert any(e["type"] == "process.output" for _, e in history(client, run["id"]))
        session = API + "/sessions/" + run["session_id"]
        client.patch(
            session, headers={"If-Match": client.get(session).headers["etag"]}, json=patch
        ).raise_for_status()
        after = history(client, run["id"])
        assert all(e["type"] != "process.output" for _, e in after)
        assert after[-1][1]["type"] == "run.finished"
