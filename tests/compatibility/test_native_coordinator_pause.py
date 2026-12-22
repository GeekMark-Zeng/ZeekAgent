"""Global coordination changes fence old model replies without losing an accepted objective."""

import json
import os
import threading
from contextlib import ExitStack, contextmanager

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    configure,
    install,
    objective,
    plan,
    wait_for,
)
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)


@contextmanager
def paused_plan(tmp_path, *, disconnect=False, restart=False):
    folder = tmp_path / "Release"
    folder.mkdir()
    text = f'Read policy.md in "{folder}" and identify the required manifest.'
    started = threading.Event()
    finish = threading.Event()

    def delayed(_):
        first = not started.is_set()
        started.set()
        assert finish.wait(8)
        if disconnect:
            return None
        item = plan(text, folder)
        item["summary"] = "Before pause" if first else "After resume"
        return response(json.dumps(item))

    with local_model(route(delayed)) as (url, calls):
        with ExitStack() as server:
            client = server.enter_context(native_client(tmp_path / "profile"))
            epoch = install(client, url)
            post(client, "/workspaces", {"root_path": str(folder)})
            path = objective(client, epoch, text, key="accepted")
            try:
                assert started.wait(8)
                job = "/jobs/" + resource(client, path)["planning"]["job_id"]
                configure(client, enabled=False)
                if restart:
                    finish.set()
                    row = wait_for(client, job, lambda j: j["status"] != "running")
                    assert row["status"] == "queued"
                    server.close()
                    client = server.enter_context(native_client(tmp_path / "profile"))
                yield client, path, job, finish, calls
            finally:
                finish.set()


def test_fast_reactivation_cannot_publish_a_previous_activation_reply(tmp_path):
    with paused_plan(tmp_path) as (client, path, job, finish, calls):
        configure(client, enabled=True)
        finish.set()
        done = wait_for(
            client, job, lambda j: j["status"] in ("succeeded", "failed", "recovery_required")
        )
        detail = resource(client, path)
        assert (
            done["status"] == "succeeded"
            and detail["planning"]["plan"]["summary"] == "After resume"
        )
        assert len(calls) == 2 and detail["work_item_count"] == 1
        assert done["result"]["usage"]["total_tokens"] == 50
        assert len(resource(client, path + "/context")["items"]) == 1


def test_disabled_coordination_retains_the_same_pending_job_through_restart(tmp_path):
    with paused_plan(tmp_path) as (client, path, job, finish, calls):
        finish.set()
        status = wait_for(client, job, lambda r: r["status"] != "running")
        assert status["status"] == "queued"
        assert resource(client, path)["work_item_count"] == 0
        assert len(calls) == 1
    with native_client(tmp_path / "profile") as reopened:
        assert resource(reopened, job)["status"] == "queued"
        assert resource(reopened, path)["work_item_count"] == 0


def test_an_unknown_outcome_is_never_reissued_on_reactivation(tmp_path):
    with paused_plan(tmp_path, disconnect=True) as (client, path, job, finish, calls):
        configure(client, enabled=True)
        finish.set()
        status = wait_for(
            client, job, lambda r: r["status"] in ("succeeded", "failed", "recovery_required")
        )
        assert status["status"] == "recovery_required"
        assert len(calls) == 1 and resource(client, path)["work_item_count"] == 0


def test_resume_after_a_restart_keeps_the_same_objective_and_current_authorization(tmp_path):
    with paused_plan(tmp_path, restart=True) as (client, path, job, _, calls):
        assert resource(client, job)["status"] == "queued" and len(calls) == 1
        configure(client, enabled=True)
        done = wait_for(
            client, job, lambda j: j["status"] in ("succeeded", "failed", "recovery_required")
        )
        detail = resource(client, path)
        assert done["status"] == "succeeded" and detail["planning"]["job_id"] == done["id"]
        assert detail["planning"]["plan"]["summary"] == "After resume"
        assert done["result"]["usage"]["total_tokens"] == 50 and len(calls) == 2
