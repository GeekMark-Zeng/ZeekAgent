"""OpenAI Responses from wire events through the native scheduler and verifier."""

import json
import os
from itertools import count

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
    wait_job,
)
from tests.compatibility.test_native_acceptance import ASSIGNMENT, report
from tests.compatibility.test_native_runtime import FINAL, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def wire(n, *, text=None, tool=None, arguments=None, completed=True):
    identity = f"resp_{n}"
    message = "completed" if completed else "incomplete"
    item_id = f"item_{n}"
    frames = [
        {
            "type": "response.created",
            "response": {"id": identity, "status": "in_progress", "output": []},
        }
    ]
    if tool:
        encoded = json.dumps(arguments)
        item = dict(
            type="function_call",
            id=item_id,
            name=tool,
            call_id=f"call_{n}",
            status="in_progress",
            arguments="",
        )
        frames.append(dict(type="response.output_item.added", output_index=0, item=item.copy()))
        for part in (encoded[:5], encoded[5:]):
            frames.append(
                dict(
                    type="response.function_call_arguments.delta",
                    output_index=0,
                    item_id=item_id,
                    delta=part,
                )
            )
        item.update(status="completed", arguments=encoded)
        frames.append(
            dict(
                type="response.function_call_arguments.done",
                output_index=0,
                item_id=item_id,
                arguments=encoded,
                name=tool,
            )
        )
    else:
        item = dict(type="message", role="assistant", id=item_id, content=[], status="in_progress")
        frames.append(dict(type="response.output_item.added", output_index=0, item=item.copy()))
        frames.append(
            dict(
                type="response.output_text.delta",
                item_id=item_id,
                output_index=0,
                content_index=0,
                delta=text,
            )
        )
        item.update(
            content=[dict(type="output_text", text=text, annotations=[])], status="completed"
        )
    usage = dict(
        input_tokens=1032,
        output_tokens=25,
        total_tokens=1057,
        input_tokens_details={"cached_tokens": 1024},
        output_tokens_details={"reasoning_tokens": 2},
    )
    frames.append(dict(type="response.output_item.done", output_index=0, item=item))
    terminal = dict(
        id=identity,
        status=message,
        output=[item],
        error=None,
        usage=usage,
        incomplete_details=None if completed else {"reason": "max_output_tokens"},
    )
    frames.append(dict(type="response." + message, response=terminal))
    data = "".join(
        f"event: {frame['type']}\ndata: {json.dumps(dict(frame, sequence_number=i))}\n\n"
        for i, frame in enumerate(frames)
    )
    return 200, data.encode(), "text/event-stream"


def responses(answer):
    ids = count(1)

    def exchange(method, path, body):
        assert (method, path) == ("POST", "/v1/responses")
        assert body["store"] is False and body["stream"] is True
        assert body["max_output_tokens"] == 128_000
        assert "response_format" not in body and "messages" not in body
        n = next(ids)
        if "conversation title" in str(body["input"][0]["content"]):
            return wire(n, text="Manifest check")
        return answer(n, body)

    return exchange


def test_independent_reads_use_separate_call_pairs_and_preserve_cache_accounting(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "policy.md").write_bytes(b"Summary\r\nA signed manifest is required.\r\n")
    observations = []

    def answer(n, body):
        items = body["input"]
        reviewing = "independent read-only verifier" in str(items[0]["content"])
        pairs = [(row["type"], row["call_id"]) for row in items if "call_id" in row]
        observations.append((reviewing, n, pairs))
        assert all(t["type"] == "function" and t["strict"] is False for t in body["tools"])
        if not pairs:
            name = "read_file" if reviewing else "read"
            assert any(tool["name"] == name for tool in body["tools"])
            return wire(n, tool=name, arguments={"path": "policy.md"})
        if not reviewing:
            return wire(n, text="The manifest must be signed.")
        instruction = items[1]["content"]
        request = json.loads(
            instruction if isinstance(instruction, str) else instruction[0]["text"]
        )
        criterion = request["assigned"][0]["criterion_id"]
        return wire(
            n,
            tool="submit_verification",
            arguments={
                "observations": [
                    {
                        "criterion_id": criterion,
                        "finding": "A signature is required.",
                        "citations": [{"path": "policy.md", "quote": "signed manifest"}],
                    }
                ]
            },
        )

    with (
        local_model(responses(answer)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint, tools=True, protocol="openai_responses")
        task = begin(client, ASSIGNMENT, folder, verification_strategy="goal")
        result = resource(client, run_path(task), FINAL)
        assert result["status"] == "succeeded", (result.get("reason"), observations)
        assert_design_schema("Run", result)
        assert report(result)["status"] == "passed"
        assert "policy.md:2" in str(report(result)["acceptance_items"])
        assert len(observations) == 4
        for (actor, issued, first), (continued, _, pairs) in (observations[:2], observations[2:]):
            assert actor == continued and first == []
            assert pairs == [
                ("function_call", f"call_{issued}"),
                ("function_call_output", f"call_{issued}"),
            ]
        assert observations[0][0] != observations[2][0]
        assert result["usage"]["total_tokens"] == 4 * 1057
        assert result["usage"]["cache_read_tokens"] == 4 * 1024


def test_incomplete_response_cannot_write_a_complete_looking_tool_item(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()

    def answer(n, _body):
        return wire(
            n,
            tool="write",
            arguments={"path": "draft.txt", "content": "incomplete"},
            completed=False,
        )

    with (
        local_model(responses(answer)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint, tools=True, protocol="openai_responses")
        task = begin(
            client, "Write a draft in draft.txt.", folder, permission_level="workspace_full"
        )
        result = resource(client, run_path(task), FINAL)
        assert result["status"] == "failed"
        assert result["usage"]["total_tokens"] == 1057
        assert not (folder / "draft.txt").exists()
        assert resource(client, run_path(task) + "/changes")["total"] == 0


def test_responses_probe_uses_the_schema_setting_without_an_sdk_default(tmp_path):
    def answer(n, body):
        return wire(n, text='{"status":"ok"}' if "JSON" in str(body["input"]) else "OK")

    with (
        local_model(responses(answer)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        configured = post(
            client,
            "/providers",
            {
                "enabled": True,
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "controlled",
                    "protocol": "openai_responses",
                    "base_url": endpoint,
                    "model_profiles": [
                        dict(
                            name="fixture",
                            context_window_tokens=1_050_000,
                            max_output_tokens=128_000,
                            vision=False,
                            tool_calling=False,
                            structured_output=True,
                        )
                    ],
                },
            },
        )
        queued = post(client, f"/providers/{configured['id']}/tests", {}, status=202)
        result = wait_job(client, queued)
        assert result["status"] == "succeeded" and result["result"]["valid"]
        assert len(calls) == 2
        assert calls[1][2]["text"]["format"]["type"] == "json_schema"
        assert "strict" not in calls[1][2]["text"]["format"]
