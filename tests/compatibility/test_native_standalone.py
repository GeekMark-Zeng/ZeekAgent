"""The production executable accepts only owned startup policy on loopback."""

import json
import os
import subprocess
from contextlib import contextmanager
from queue import Queue
from threading import Thread

import httpx
import pytest

from tests.compatibility.native_service import (
    API,
    BIN,
    SUFFIX,
    begin,
    local_model,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, messages, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires a built service."
)
SERVER = BIN / ("zeekagent-server" + SUFFIX)


def launch(tmp_path, *args, **source):
    env = {key: value for key, value in os.environ.items() if not key.startswith("ZEEK_")}
    env.update(source)
    return subprocess.Popen(
        [SERVER, *args],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


@contextmanager
def standalone(tmp_path, *args, **source):
    with launch(tmp_path, "--port", "0", *args, **source) as server:
        try:
            queue = Queue()
            Thread(target=lambda: queue.put(server.stdout.readline(4096)), daemon=True).start()
            announcement = queue.get(timeout=8)
            assert announcement.startswith("STUDIO_CORE_READY "), announcement
            notice = json.loads(announcement.partition(" ")[2])
            assert notice["nonce"] is None and notice["pid"] == server.pid
            assert notice["endpoint"].startswith("http://127.0.0.1:")
            with httpx.Client(base_url=notice["endpoint"], trust_env=False, timeout=8) as client:
                yield client
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(5)


def test_environment_profile_resolves_without_writing_the_launch_directory(tmp_path):
    profile = tmp_path / "state"
    with standalone(tmp_path, ZEEK_DATA_DIR=str(profile), ZEEK_PORT="8123") as client:
        assert client.get(API + "/health").json()["storage"] == "ready"
        assert (profile / "native.sqlite3").is_file()
    assert not (tmp_path / "native.sqlite3").exists()


def test_command_line_profile_takes_precedence_over_environment(tmp_path):
    override = tmp_path / "override"
    previous = tmp_path / "untouched"
    with standalone(tmp_path, "--data-dir", str(override), ZEEK_DATA_DIR=str(previous)):
        assert (override / "native.sqlite3").is_file()
    assert not previous.exists()


def test_configured_host_cannot_expose_the_local_service(tmp_path):
    profile = tmp_path / "state"
    with launch(tmp_path, "--port", "0", "--data-dir", profile, ZEEK_HOST="192.0.2.50") as server:
        try:
            status = Queue()
            Thread(target=lambda: status.put(server.stdout.readline(4096)), daemon=True).start()
            assert status.get(timeout=8) == ""
            assert server.wait(5) != 0 and not profile.exists()
        finally:
            if server.poll() is None:
                server.terminate()


def test_only_the_selected_loopback_origin_is_accepted(tmp_path):
    ui = "http://127.0.0.1:1441"
    opts = dict(ZEEK_ALLOWED_ORIGINS=json.dumps([ui]))
    with standalone(tmp_path, "--data-dir", str(tmp_path / "profile"), **opts) as client:
        result = client.get(API + "/health", headers={"Origin": ui})
        assert result.headers.get("access-control-allow-origin") == ui
        assert (
            client.get(API + "/health", headers={"Origin": "http://127.0.0.1:1442"}).status_code
            == 403
        )


@pytest.mark.parametrize("field", ["DEPTH", "ITEMS"])
def test_document_limits_are_checked_before_schema_or_effects(tmp_path, field):
    with standalone(
        tmp_path, "--data-dir", str(tmp_path / "profile"), **{"ZEEK_MAX_DOCUMENT_" + field: "2"}
    ) as client:
        response = client.post(
            API + "/workspaces", headers={"Idempotency-Key": "depth"}, json={"x": {"y": {"z": 1}}}
        )
        assert response.status_code == 413
        assert not client.get(API + "/workspaces").json()["items"]


def test_disabled_minimal_mode_is_not_offered_or_admitted(tmp_path):
    settings = dict(ZEEK_HARNESS_DISABLED="sim_harness")
    with local_model(lambda *_: pytest.fail("a rejected session cannot issue a request")) as (
        endpoint,
        calls,
    ):
        with standalone(tmp_path, "--data-dir", str(tmp_path / "profile"), **settings) as client:
            assert client.get(API + "/service/settings").json()["available_harness_modes"] == [
                "standard"
            ]
            provider(client, endpoint, tools=True)
            result = post(
                client,
                "/sessions",
                {
                    "input": {"content_blocks": [{"type": "text", "text": "Hello."}]},
                    "model_ref": "controlled/fixture",
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "harness_mode": "sim",
                },
                status=409,
            )
            assert result["error"]["details"]["reason"] == "sim_unavailable"
            assert not calls


def test_static_tools_preserve_single_developer_and_read_only_bounds(tmp_path):
    with local_model(route(lambda _: response("Ready"))) as (url, calls):
        with standalone(
            tmp_path,
            "--data-dir",
            tmp_path / "profile",
            ZEEK_HARNESS_DISABLED="dynamic_tools,compact_prompts,working_context,simplified_execution",
        ) as client:
            provider(client, url, tools=True)
            directory = tmp_path / "project"
            directory.mkdir()
            item = begin(client, "Hello", directory)
            assert resource(client, run_path(item), FINAL)["status"] == "succeeded"
            primary = next(
                data for _, _, data in calls if "conversation title" not in str(data["messages"][0])
            )
            names = {tool["function"]["name"] for tool in primary["tools"]}
            assert {"read_file", "search_content", "ask_user"} <= names, names
            assert names.isdisjoint(
                {"search_tools", "manage_context", "start_agent_task", "write_file", "run_shell"}
            )
            assert "Work as the user's single workspace assistant." not in str(
                primary["messages"][0]
            )


@pytest.mark.parametrize("disabled", [False, True])
def test_feedback_is_transient_and_does_not_request_another_generation(tmp_path, disabled):
    requests = []

    def model(data):
        index = len(requests)
        requests.append(data)
        if index < 9:
            return response(tool="read", name=f"lookup-{index}", directory=".")
        return response("All nine notes are available.")

    settings = {"ZEEK_HARNESS_DISABLED": "resource_feedback"} if disabled else {}
    with local_model(route(model)) as (url, _):
        with standalone(tmp_path, "--data-dir", tmp_path / "profile", **settings) as client:
            provider(client, url, tools=True)
            directory = tmp_path / "project"
            directory.mkdir()
            for i in range(9):
                (directory / f"note-{i}.txt").write_text(f"Note number {i}.")
            item = begin(client, "What is in the folder?", directory)
            final = resource(client, run_path(item), FINAL)
            assert final["status"] == "succeeded", final.get("reason")
            assert len(requests) == 10
            marker = "[Runtime data only:"
            visible = [n for n, data in enumerate(requests) if marker in str(data["messages"])]
            assert visible == ([] if disabled else [8])
            if not disabled:
                note = str(requests[8]["messages"][-1])
                assert "context ~" in note and "input 160" in note and "output 40" in note
            assert marker not in str(messages(client, item))


def test_rejected_history_review_never_creates_or_activates_a_profile(tmp_path):
    target = tmp_path / "empty-candidate"
    target.mkdir()
    with launch(tmp_path, "--data-dir", target, "--review-sha256", "a" * 64) as server:
        output, _ = server.communicate(timeout=8)
        assert server.returncode and "STUDIO_CORE_READY" not in output
    assert list(target.iterdir()) == []


def test_managed_startup_never_inherits_unpaired_launch_inputs(tmp_path):
    from pytest import MonkeyPatch

    from tests.compatibility.native_service import native_client

    unmanaged = tmp_path / "not-selected"
    with MonkeyPatch.context() as patch:
        patch.setenv("ZEEK_DATA_DIR", str(unmanaged))
        patch.setenv("ZEEK_DEFAULT_MODEL", "unknown/fixture")
        patch.setenv("ZEEK_HARNESS_DISABLED", "sim_harness")
        patch.setenv("ZEEK_ALLOWED_ORIGINS", '["http://127.0.0.1:1441"]')
        patch.setenv("ZEEK_MAX_DOCUMENT_ITEMS", "0")
        with native_client(tmp_path / "owned") as client:
            state = client.get(API + "/service/settings").raise_for_status().json()
            assert state["available_harness_modes"] == ["standard", "sim"]
            assert not state["allowed_origins"] and not state["default_model_ref"]
    assert not unmanaged.exists()
