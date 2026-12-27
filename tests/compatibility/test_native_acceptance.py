"""Acceptance follows actual independent observations over an isolated profile."""

import json
import os
import threading

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)

ASSIGNMENT = "Read policy.md and identify the required manifest."


def reviewer(data):
    return "independent read-only verifier" in data["messages"][0]["content"]


def assignment(data):
    content = data["messages"][1]["content"]
    return json.loads(content if isinstance(content, str) else content[0]["text"])


def policy(tmp_path, *, inspect=True, quote="signed manifest"):
    project = tmp_path / "project"
    project.mkdir()
    original = b"Header\r\nA signed manifest is required.\r\nOther text.\r\n"
    (project / "policy.md").write_bytes(original)
    stages = []

    def reply(data):
        read = data["messages"][-1]["role"] == "tool"
        if not reviewer(data):
            stages.append("developer")
            if not read:
                return response(tool="read_file", name="read-policy", path="policy.md")
            return response("The manifest must be signed.")
        stages.append("reviewer")
        if inspect and not read:
            return response(tool="read_file", name="verify-policy", path="policy.md")
        item = assignment(data)["assigned"][0]
        assert item["requirement"] == ASSIGNMENT
        return response(
            tool="submit_verification",
            name="submit",
            observations=[
                {
                    "criterion_id": item["criterion_id"],
                    "finding": "The manifest must be signed.",
                    "citations": [{"path": "policy.md", "quote": quote}],
                }
            ],
        )

    profile = tmp_path / "service"
    with local_model(route(reply)) as (endpoint, _):
        with native_client(profile) as client:
            provider(client, endpoint, tools=True)
            first = begin(client, ASSIGNMENT, project, verification_strategy="goal")
            path = run_path(first)
            run = resource(client, path, FINAL)
            resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        with native_client(profile) as client:
            assert resource(client, path) == run
            assert_design_schema("Run", run)
            assert (project / "policy.md").read_bytes() == original
            actors = resource(client, path + "/invocations")["items"]
            return run, actors, stages


def report(run):
    return next(
        p["details"]["reports"]["acceptance"]["report"]
        for p in run["phases"]
        if "reports" in p["details"]
    )


def test_goal_delivery_rechecks_independent_original_bytes_after_restart(tmp_path):
    run, actors, stages = policy(tmp_path)
    assert run["status"] == "succeeded", (run.get("reason"), stages, actors)
    assert stages == ["developer"] * 2 + ["reviewer"] * 2
    assert run["usage"]["total_tokens"] == 4 * 25
    assert sorted(i["kind"] for i in actors) == ["command_check", "main_agent"]
    decision = report(run)
    assert decision["status"] == "passed"
    assert "policy.md:2" in str(decision["acceptance_items"])


@pytest.mark.parametrize(
    "inspect, quote", [(False, "signed manifest"), (True, "unsigned manifest")]
)
def test_goal_delivery_rejects_inherited_or_invented_evidence(tmp_path, inspect, quote):
    run, actors, stages = policy(tmp_path, inspect=inspect, quote=quote)
    assert run["status"] == "failed", (run.get("reason"), stages, actors)
    assert 1 <= stages.count("reviewer") <= 4
    assert report(run)["status"] == "blocked"


def test_new_input_during_review_supersedes_only_the_old_review(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "policy.md").write_bytes(b"A signed manifest is required.")
    verifying, proceed = threading.Event(), threading.Event()
    revisions = []
    inputs = []
    extra = "Quote the relevant rule."

    def exchange(data):
        if not reviewer(data):
            inputs.append(str(data["messages"]))
            return response("The manifest must be signed.")
        assigned = assignment(data)["assigned"]
        if not verifying.is_set():
            verifying.set()
            assert proceed.wait(6)
            return response(
                tool="report_missing_evidence", reason="This older review was superseded."
            )
        if data["messages"][-1]["role"] != "tool":
            revisions.append([item["requirement"] for item in assigned])
            return response(tool="read_file", name="read-after-input", path="policy.md")
        return response(
            tool="submit_verification",
            observations=[
                {
                    "criterion_id": item["criterion_id"],
                    "finding": "A signed manifest is required.",
                    "citations": [{"path": "policy.md", "quote": "A signed manifest is required."}],
                }
                for item in assigned
            ],
        )

    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "service") as client,
    ):
        provider(client, endpoint, tools=True)
        first = begin(client, ASSIGNMENT, folder, verification_strategy="goal")
        path = run_path(first)
        try:
            assert verifying.wait(6)
            current = resource(client, path)
            post(
                client,
                path + "/inputs",
                {
                    "kind": "steer",
                    "expected_generation": current["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": extra}]},
                },
                status=202,
                headers={"If-Match": f'"{current["version"]}"'},
            )
        finally:
            proceed.set()
        done = resource(client, path, FINAL)
        assert len(inputs) == 2 and extra in inputs[-1], (done["status"], done.get("reason"))
        assert revisions == [[ASSIGNMENT, extra]]
        assert done["status"] == "succeeded", done.get("reason")
        assert sorted(i["status"] for i in resource(client, path + "/invocations")["items"]) == [
            "cancelled",
            "succeeded",
            "succeeded",
        ]


def test_definitive_reviewer_truncation_blocks_instead_of_claiming_an_unknown_effect(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "policy.md").write_bytes(b"A signed manifest is required.")

    def exchange(data):
        if reviewer(data):
            return response("The file says", finish="length")
        return response("The manifest must be signed.")

    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "service") as client,
    ):
        provider(client, endpoint, tools=True)
        first = begin(client, ASSIGNMENT, folder, verification_strategy="goal")
        done = resource(client, run_path(first), FINAL)
        assert done["status"] == "failed", done.get("reason")
        assert report(done)["status"] == "blocked"
        assert not any(
            item["status"] == "running"
            for item in resource(client, run_path(first) + "/invocations")["items"]
        )
