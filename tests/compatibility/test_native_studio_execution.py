"""Studio write operations against the actual native server and a local, offline model."""

import os

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def configure(client, endpoint, *, tools=False, levels=("low", "high"), alternate=False):
    extras = (
        [
            {
                "name": "next",
                "context_window_tokens": 1_050_000,
                "max_output_tokens": 128_000,
                "vision": False,
                "tool_calling": tools,
                "structured_output": False,
            }
        ]
        if alternate
        else []
    )
    return post(
        client,
        "/providers",
        {
            "definition": {
                "name": "controlled",
                "protocol": "openai_chat",
                "base_url": endpoint,
                "model_profiles": [
                    {
                        "name": "fixture",
                        "context_window_tokens": 1_050_000,
                        "max_output_tokens": 128_000,
                        "reasoning": True,
                        "reasoning_effort": "low",
                        "reasoning_effort_levels": list(levels),
                        "vision": False,
                        "tool_calling": tools,
                        "structured_output": False,
                    },
                    *extras,
                ],
            },
            "enabled": True,
            "write_scope": {"scope": "user"},
        },
    )


def test_studio_reasoning_effort_reaches_only_the_selected_session(tmp_path):
    selected = []

    def answer(body):
        selected.append(body.get("reasoning_effort"))
        return response("Hello")

    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "native") as client:
        configure(client, endpoint)
        for effort in ("high", None):
            first = begin(client, "Hello", reasoning_effort=effort)
            assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
    assert selected == ["high", "low"]


def test_unsupported_studio_effort_never_starts_a_model_request(tmp_path):
    with local_model(route(lambda _: response("Hello"))) as (endpoint, seen):
        with native_client(tmp_path / "native") as client:
            configure(client, endpoint)
            submitted = client.post(
                API + "/sessions",
                headers={"Idempotency-Key": "unsupported-effort"},
                json={
                    "input": {"content_blocks": [{"type": "text", "text": "Hello"}]},
                    "model_ref": "controlled/fixture",
                    "workspace_id": None,
                    "reasoning_effort": "medium",
                    "execution_mode": "trusted_local",
                    "permission_level": "workspace_readonly",
                },
            )
            assert submitted.status_code == 422
            assert submitted.json()["error"]["details"]["reason"] == "reasoning_effort_unsupported"
            assert not resource(client, "/sessions")["items"]
        assert not seen


def test_accepted_effort_survives_session_reset_and_restart(tmp_path):
    observed = []

    def answer(body):
        observed.append(body["reasoning_effort"])
        if len(observed) == 1:
            return response(tool="ask_user", prompt="What region?")
        return response("Noted.")

    with local_model(route(answer)) as (endpoint, _):
        with native_client(tmp_path / "native") as client:
            configure(client, endpoint, tools=True)
            first = begin(
                client, "Ask for a region.", reasoning_effort="high", harness_mode="standard"
            )
            run = resource(client, run_path(first), FINAL)
            assert run["status"] == "waiting_input"
            (question,) = resource(client, run_path(first) + "/questions")["items"]
            resource(client, "/jobs/" + first["title_job_id"], FINAL)
            session = "/sessions/" + first["session"]["id"]
            before = client.get(API + session).raise_for_status()
            client.patch(
                API + session,
                headers={"If-Match": before.headers["etag"]},
                json={"reasoning_effort": None},
            ).raise_for_status()
        with native_client(tmp_path / "native") as client:
            post(
                client,
                run_path(first) + "/inputs",
                {
                    "kind": "answer",
                    "question_id": question["id"],
                    "expected_generation": run["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": "West"}]},
                },
                status=202,
                headers={"If-Match": f'"{run["version"]}"'},
            )
            done = resource(client, run_path(first), ("succeeded", "failed", "recovery_required"))
            assert done["status"] == "succeeded"
            assert resource(client, session)["reasoning_effort"] is None
            assert resource(client, session + "/context")["reasoning_effort"] == "high"
    assert observed == ["high", "high"]


def test_custom_effort_remains_supported_when_levels_are_unspecified(tmp_path):
    selected = []
    with (
        local_model(
            route(lambda body: selected.append(body["reasoning_effort"]) or response("Hi"))
        ) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, endpoint, levels=())
        first = begin(client, "Hello", reasoning_effort="custom-level")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
    assert selected == ["custom-level"]


def test_hyper_review_and_execution_use_the_work_item_effort_not_the_planning_default(tmp_path):
    from tests.compatibility.test_native_coordination import (
        MODEL,
        ROOT,
        dispatch_case,
        objective,
        wait_for,
    )
    from tests.compatibility.test_native_coordination import (
        configure as coordinate,
    )

    folder = tmp_path / "release"
    folder.mkdir()
    prompt, _, exchange = dispatch_case(folder)
    selected = []

    def answer(body):
        selected.append(body.get("reasoning_effort"))
        return exchange(body)

    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "native") as client:
        configure(client, endpoint, tools=True)
        epoch = coordinate(client, enabled=True, dispatch_enabled=True, coordinator_model_ref=MODEL)
        post(client, "/workspaces", {"root_path": str(folder)})
        path = objective(
            client,
            epoch,
            prompt,
            execution_settings={
                "model_ref": MODEL,
                "harness_mode": "sim",
                "verification_strategy": "goal",
                "permission_level": "workspace_readonly",
                "reasoning_effort": "high",
            },
        )
        goal = wait_for(client, path, lambda row: row["closure"] == "completed")
        (task,) = resource(client, ROOT + "/tasks?objective_id=" + goal["id"])["items"]
        detail = resource(client, ROOT + "/tasks/" + task["id"])
        assert detail["current_reasoning_effort"] == "high"
        assert detail["run_permission"] == "workspace_readonly"
    assert selected == ["low", "high", "high", "high", "high"]


def test_work_item_reset_does_not_validate_a_stale_session_effort_against_its_new_model(tmp_path):
    from tests.compatibility.test_native_coordination import (
        MODEL,
        ROOT,
        dispatch_case,
        objective,
        wait_for,
    )
    from tests.compatibility.test_native_coordination import (
        configure as coordinate,
    )
    from tests.compatibility.test_native_task_controls import settings

    project = tmp_path / "release"
    project.mkdir()
    prompt, _, exchange = dispatch_case(project)
    selected = []

    def answer(body):
        if body["model"] == "next":
            selected.append(body.get("reasoning_effort"))
            return response("The review has been noted.")
        return exchange(body)

    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "native") as client:
        configure(client, endpoint, tools=True, alternate=True)
        epoch = coordinate(client, enabled=True, dispatch_enabled=True, coordinator_model_ref=MODEL)
        post(client, "/workspaces", {"root_path": str(project)})
        path = objective(
            client,
            epoch,
            prompt,
            execution_settings={
                "model_ref": MODEL,
                "harness_mode": "sim",
                "verification_strategy": "goal",
                "permission_level": "workspace_readonly",
                "reasoning_effort": "high",
            },
        )
        goal = wait_for(client, path, lambda row: row["closure"] == "completed")
        (task,) = resource(client, ROOT + "/tasks?objective_id=" + goal["id"])["items"]
        detail = resource(client, ROOT + "/tasks/" + task["id"])
        settings(client, epoch, detail, {"model_ref": "controlled/next", "reasoning_effort": None})
        path = "/sessions/" + detail["session_id"]
        body = {
            "development_id": detail["development_id"],
            "development_action": "continue",
            "input": {"content_blocks": [{"type": "text", "text": "Confirm receipt."}]},
        }
        denied = post(client, path + "/turns", {**body, "model_ref": MODEL}, status=409)
        assert denied["error"]["details"]["reason"] == "coordinator_model_change_required"
        posted = post(client, path + "/turns", body, status=202)
        run = resource(client, "/runs/" + posted["run_id"], FINAL)
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        assert resource(client, path)["reasoning_effort"] == "high"
    assert selected and all(value is None for value in selected)
