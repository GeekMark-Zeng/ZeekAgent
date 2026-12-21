"""Model job contracts through a real server with an offline, unprivileged loopback peer."""

import json
import os
import sqlite3
import time
from contextlib import closing

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    local_model,
    native_client,
    post,
    provider,
    wait_job,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def completion(text):
    return {
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 1, "total_tokens": 8},
    }


def test_probe_replay_across_restart_does_not_rebill_or_double_count(tmp_path):
    def request(_, path, body):
        assert path == "/v1/chat/completions"
        assert body["max_completion_tokens"] == 128_000
        return completion('{"status":"ok"}' if "JSON" in body["messages"][0]["content"] else "OK")

    with local_model(request) as (endpoint, calls):
        with native_client(tmp_path / "candidate") as client:
            model = provider(client, endpoint)
            assert_design_schema("Provider", model)
            path = f"/providers/{model['id']}/tests"
            queued = post(client, path, {}, "same", 202)
            assert_design_schema("JobAccepted", queued)
            done = wait_job(client, queued)
            assert_design_schema("Job", done)
            assert done["status"] == "succeeded", done
            assert done["result"]["valid"]
            assert done["result"]["usage"]["total_tokens"] == 16
        with native_client(tmp_path / "candidate") as client:
            assert post(client, path, {}, "same", 202) == queued
            assert wait_job(client, queued) == done
        assert len(calls) == 2


def test_provider_discovery_is_visible_after_job_commit(tmp_path):
    with local_model(lambda *_: {"data": [{"id": "discovered-1", "object": "model"}]}) as (
        endpoint,
        calls,
    ):
        with native_client(tmp_path / "service") as client:
            model = provider(client, endpoint)
            path = f"/providers/{model['id']}/models"
            result = wait_job(client, post(client, path + "/discover", {}, status=202))
            assert result["status"] == "succeeded", result
            assert_design_schema("Job", result)
            models = client.get(API + path).raise_for_status().json()
            assert_design_schema("ModelPage", models)
            assert "discovered-1" in {entry["name"] for entry in models["items"]}
            assert calls == [("GET", "/v1/models", None)]


def test_disconnected_probe_stays_uncertain_after_restart(tmp_path):
    with local_model(lambda *_: None) as (endpoint, calls):
        with native_client(tmp_path / "candidate") as client:
            model = provider(client, endpoint)
            job = post(client, f"/providers/{model['id']}/tests", {}, status=202)
            done = wait_job(client, job)
            assert done["status"] == "recovery_required", done
        with native_client(tmp_path / "candidate") as client:
            assert wait_job(client, job) == done
            response = client.post(
                API + f"/jobs/{job['job_id']}/resume",
                headers={"Idempotency-Key": "retry", "If-Match": f'"{done["version"]}"'},
                json={"expected_version": done["version"]},
            )
            assert response.status_code == 409, response.json()
        assert len(calls) == 1


def test_truncated_text_cannot_become_a_valid_capability_test(tmp_path):
    result = completion("partial")
    result["choices"][0]["finish_reason"] = "length"
    with (
        local_model(lambda *_: result) as (endpoint, calls),
        native_client(tmp_path / "candidate") as client,
    ):
        model = provider(client, endpoint)
        job = post(client, f"/providers/{model['id']}/tests", {}, status=202)
        observed = wait_job(client, job)
        assert observed["result"]["valid"] is False
        assert_design_schema("Job", observed)
        assert len(calls) == 1


def test_discovery_reports_the_number_of_incomplete_profiles(tmp_path):
    with local_model(lambda *_: {"data": [{"id": "unknown"}]}) as (endpoint, _):
        with native_client(tmp_path / "candidate") as client:
            model = provider(client, endpoint)
            job = post(client, f"/providers/{model['id']}/models/discover", {}, status=202)
            done = wait_job(client, job)
            items = done["result"]["diagnostics"]
            assert [(d["code"], d["details"]["model_count"]) for d in items] == [
                ("model_capabilities_incomplete", 1)
            ]


def test_whole_provider_probe_respects_shorter_service_limit(tmp_path):
    def delayed(*_):
        time.sleep(0.72)
        return completion('{"status":"ok"}')

    directory = tmp_path / "candidate"
    with local_model(delayed) as (endpoint, _):
        with native_client(directory) as client:
            model = provider(client, endpoint)
            settings = client.get(API + "/service/settings").raise_for_status()
            client.patch(
                API + "/service/settings",
                json={"limits": {"tool_timeout_seconds": 1}},
                headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "change-limit"},
            ).raise_for_status()
        with native_client(directory) as client:
            job = post(client, f"/providers/{model['id']}/tests", {}, status=202)
            result = wait_job(client, job)["result"]
            assert result["valid"] is False
            assert result["diagnostics"][0]["code"] == "provider_test_timeout"


def test_probe_preserves_each_wire_receipt_even_when_the_last_document_is_invalid(tmp_path):
    def respond(_, path, body):
        assert path == "/v1/chat/completions"
        if "JSON" in body["messages"][0]["content"]:
            return 200, b'{"missing":', "application/json"
        return completion("OK")

    directory = tmp_path / "candidate"
    with local_model(respond) as (endpoint, _), native_client(directory) as client:
        model = provider(client, endpoint)
        job = post(client, f"/providers/{model['id']}/tests", {}, status=202)
        done = wait_job(client, job)
        assert done["status"] == "failed", done
    with closing(
        sqlite3.connect((directory / "native.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        rows = db.execute(
            "SELECT ordinal,request_digest,receipt_json FROM zeek_model_requests ORDER BY ordinal"
        ).fetchall()
    assert len(rows) == 2
    for ordinal, digest, receipt in rows:
        assert receipt is not None
        record = json.loads(receipt)
        assert record["ordinal"] == ordinal and record["request_digest"] == digest
        assert record["response_digest"].startswith("sha256:")


def test_router_and_selected_model_each_retain_their_own_admission(tmp_path):
    def leaf(_, path, body):
        assert path == "/v1/chat/completions"
        return completion('{"status":"ok"}' if "JSON" in body["messages"][0]["content"] else "OK")

    directory = tmp_path / "candidate"
    with (
        local_model(leaf) as (endpoint, calls),
        local_model(lambda *_: {"model_id": "one"}) as (router, decisions),
        native_client(directory) as client,
    ):
        model = provider(client, endpoint)
        definition = {
            "name": "router",
            "protocol": "kalibr_router",
            "base_url": router,
            "integration_id": "chatkalibr",
            "sdk_runtime_ref": "sdk_" + "a" * 64,
            "model_profiles": model["definition"]["model_profiles"],
            "kalibr": {
                "tenant_id": "tenant-a",
                "goal": "fixed",
                "paths": {"one": "controlled/fixture"},
            },
        }
        root = post(
            client,
            "/providers",
            {"definition": definition, "enabled": True, "write_scope": {"scope": "user"}},
        )
        job = post(client, f"/providers/{root['id']}/tests", {}, status=202)
        done = wait_job(client, job)
        assert done["status"] == "succeeded", done
        assert done["result"]["valid"]
        assert len(calls) == len(decisions) == 2
        assert all("messages" not in body for _, _, body in decisions)
    with closing(
        sqlite3.connect((directory / "native.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        rows = db.execute(
            "SELECT provider_id,ordinal FROM zeek_model_requests "
            "WHERE receipt_json IS NOT NULL ORDER BY rowid"
        ).fetchall()
        assert rows == [(root["id"], 0), (model["id"], 128), (root["id"], 1), (model["id"], 129)]
