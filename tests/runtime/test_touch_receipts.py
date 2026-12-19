"""A browser action's input, process output and referencing run must stay bound."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.integration.test_browser_touch import observation, scenario
from zeekagent.adapters.engines.runtime.verification.browser_touch_evidence import (
    bind_touch_receipts,
)
from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore


def output():
    return {
        "backend": "playwright_sdk",
        "engine": "chromium",
        "runtime": "electron",
        "security_profile": "electron_sandboxed_snapshot_v1",
        "security": {
            "manual_intervention": False,
            "renderer_sandbox": True,
            "isolated_session": True,
            "node_integration_disabled": True,
        },
        "error": "",
        "completed_calls": 4,
        "assertions": 1,
        "steps": [
            {"tool": "browser_navigate", "status": "success"},
            {"tool": "browser_resize", "status": "success"},
            {"tool": "browser_tap", "status": "success", "touch": observation()},
            {"tool": "browser_verify_text_visible", "status": "success"},
        ],
    }


async def bind(temp, *, fault=None):
    owner = SimpleNamespace(id="process", run_id="run", stdout_artifact_id="stdout")
    store = SimpleNamespace(blobs=BlobStore(temp, 65536))
    actions = {
        owner.id: {
            "validation_backend": "playwright_sdk",
            "browser_scenario": scenario(),
        }
    }
    report = output()
    if fault == "intervened":
        report["security"]["manual_intervention"] = True
    if fault == "shared":
        report["security"]["isolated_session"] = False
    if fault == "unsandboxed":
        report["security"]["renderer_sandbox"] = False
    if fault == "incomplete":
        report["steps"].pop()
    if fault == "displaced":
        report["steps"][1]["touch"] = report["steps"][2].pop("touch")
    if fault == "boolean_count":
        report["assertions"] = True
    if fault == "failed":
        report["steps"][-1]["status"] = "error"
    body = json.dumps(report).encode()
    digest = store.blobs.put(body)
    if fault == "tampered":
        (store.blobs.root / digest.removeprefix("sha256:")).write_bytes(
            body.replace(b"true", b"null")
        )
    artifact = {
        "id": "stdout",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "content_url": "/api/v1/artifacts/stdout/content",
        "media_type": "application/octet-stream",
        "filename": "process-stdout.log",
        "status": "ready",
        "digest": digest,
        "byte_length": len(body),
        "origin": {
            "kind": "process",
            "process_id": "process",
            "run_id": "run",
            "stream": "stdout",
            "complete": True,
        },
    }
    if fault in {"process_id", "stream", "run_id", "kind"}:
        artifact["origin"][fault] = "other"
    if fault in {"id", "filename"}:
        artifact[fault] = "other"
    if fault == "partial":
        artifact["origin"]["complete"] = False
    logs = {} if fault == "unowned" else {owner.id: artifact}
    queries = SimpleNamespace(browser_outputs=AsyncMock(return_value=logs))
    rejected = await bind_touch_receipts(
        queries, None if fault == "missing_store" else store, [owner], actions
    )
    return rejected, actions


async def test_owned_tap_is_reconstructed_from_the_sealed_output(tmp_path):
    rejected, actions = await bind(tmp_path)
    assert not rejected
    assert actions["process"]["verified_taps"] == frozenset({1})


@pytest.mark.parametrize(
    "fault",
    [
        "intervened",
        "shared",
        "unsandboxed",
        "incomplete",
        "displaced",
        "boolean_count",
        "failed",
        "tampered",
        "process_id",
        "run_id",
        "stream",
        "kind",
        "id",
        "filename",
        "partial",
        "unowned",
        "missing_store",
    ],
)
async def test_invalid_touch_output_supplies_no_usable_process(tmp_path, fault):
    rejected, actions = await bind(tmp_path, fault=fault)
    assert rejected == {"process"}
    assert not actions
