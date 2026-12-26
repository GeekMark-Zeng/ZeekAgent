"""Only an unestablished catalog connection can rule out delivery after admission."""

import os
import socket
from threading import Event

import pytest

from tests.compatibility.native_service import (
    API,
    local_model,
    native_client,
    post,
    provider,
    resource,
    wait_job,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def operation(client, job):
    (record,) = resource(client, f"/jobs/{job['job_id']}/operations")["items"]
    return record


def test_refused_catalog_connection_fails_without_reconciliation_or_replay(tmp_path):
    directory = tmp_path / "profile"
    # Reserve a loopback port without listening. No unrelated process can accept the request.
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        endpoint = f"http://127.0.0.1:{port.getsockname()[1]}/private-route"
        with native_client(directory) as client:
            model = provider(client, endpoint)
            path = f"/providers/{model['id']}/models/discover"
            job = post(client, path, {}, "discovery", status=202)
            done = wait_job(client, job)
            assert done["status"] == "failed", done
            assert operation(client, job)["status"] == "failed"
            (notice,) = done["diagnostics"]
            assert notice["code"] == "model_failed"
            assert "could not connect" in notice["message"].lower()
            assert "127.0.0.1" not in str(notice) and "private-route" not in str(notice)
            assert not notice["details"]
        port.listen()
        with native_client(directory) as client:
            assert post(client, path, {}, "discovery", status=202) == job
            assert wait_job(client, job) == done
            assert operation(client, job)["status"] == "failed"
        port.setblocking(False)
        with pytest.raises(BlockingIOError):
            port.accept()


def test_catalog_disconnect_after_receiving_get_still_requires_recovery(tmp_path):
    with local_model(lambda *_: None) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            model = provider(client, endpoint)
            job = post(client, f"/providers/{model['id']}/models/discover", {}, status=202)
            assert wait_job(client, job)["status"] == "recovery_required"
            assert operation(client, job)["status"] == "unknown"
        assert calls == [("GET", "/v1/models", None)]


def test_catalog_deadline_after_receiving_get_still_requires_recovery(tmp_path):
    directory = tmp_path / "profile"
    release = Event()

    def delayed(*_):
        release.wait(timeout=5)
        return {"data": []}

    with native_client(directory) as client:
        settings = client.get(API + "/service/settings").raise_for_status()
        client.patch(
            API + "/service/settings",
            json={"limits": {"tool_timeout_seconds": 1}},
            headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "short-limit"},
        ).raise_for_status()
    with local_model(delayed) as (endpoint, calls), native_client(directory) as client:
        model = provider(client, endpoint)
        try:
            job = post(client, f"/providers/{model['id']}/models/discover", {}, status=202)
            assert wait_job(client, job)["status"] == "recovery_required"
            assert operation(client, job)["status"] == "unknown"
            assert calls == [("GET", "/v1/models", None)]
        finally:
            release.set()


def test_refused_probe_does_not_change_post_recovery_policy(tmp_path):
    with socket.socket() as port, native_client(tmp_path / "profile") as client:
        port.bind(("127.0.0.1", 0))
        model = provider(client, f"http://127.0.0.1:{port.getsockname()[1]}/v1")
        job = post(client, f"/providers/{model['id']}/tests", {}, status=202)
        assert wait_job(client, job)["status"] == "recovery_required"
        assert operation(client, job)["status"] == "unknown"
