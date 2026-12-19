"""Workflow conversion preserves declarations without compiling or executing a draft."""

import asyncio
from copy import deepcopy
from pathlib import Path
from threading import Event

import httpx
import pytest
import yaml
from sqlalchemy import func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.config import AppSettings


@pytest.fixture
def document():
    source = Path(__file__).parents[2] / "contracts/api/openapi/schemas/workflows-1.yaml"
    return deepcopy(
        yaml.safe_load(source.read_text(encoding="utf-8"))["WorkflowDocument"]["examples"][0]
    )


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as client:
        yield client


async def convert(client, document=None, source="graph", target="yaml", key="conversion", **fields):
    body = {"source": source, "target": target, **fields}
    if document is not None:
        body["document"] = document
    return await client.post(
        "/api/v1/workflow-conversions", json=body, headers={"Idempotency-Key": key}
    )


async def test_roundtrip_preserves_all_five_node_types_and_never_creates_execution(
    app, client, document
):
    document["display"] = {"positions": {"draft": {"x": 1, "y": 2}}}
    response = await convert(client, document)
    assert response.status_code == 200, response.text
    result = response.json()
    assert_design_schema("WorkflowConversionResult", result)
    assert result["document"] is None
    assert yaml.safe_load(result["yaml"]) == document
    assert result["requires_confirmation"] is True
    assert result["diagnostics"][0]["code"] == "workflow_draft_uncompiled"
    assert "compiled_graph_digest" not in result
    assert any(item.startswith("mcp:") for item in result["inferred_dependencies"])
    back = await convert(client, source="yaml", target="graph", yaml=result["yaml"], key="back")
    assert back.status_code == 200, back.text
    assert back.json()["document"] == document
    assert back.json()["yaml"] is None
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(runs)) == 0
        assert await connection.scalar(select(func.count()).select_from(jobs)) == 0


async def test_conversion_idempotency_replays_exact_draft_and_rejects_changed_source(
    client, document
):
    first = await convert(client, document)
    assert (await convert(client, document)).json() == first.json()
    document["version"] = "2.0.0"
    assert (await convert(client, document)).status_code == 409


@pytest.mark.parametrize("source", ["graph", "yaml"])
async def test_code_nodes_are_rejected_with_v1_v2_diagnostic(client, document, source):
    document["nodes"]["draft"]["type"] = "code"
    response = (
        await convert(client, document)
        if source == "graph"
        else await convert(client, source="yaml", yaml=yaml.safe_dump(document))
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "node_type_not_supported"
    assert error["details"] == {
        "node_id": "draft",
        "node_type": "code",
        "current_phase": "V1",
        "supported_phase": "V2",
    }


@pytest.mark.parametrize(
    "source",
    [
        "id: first\nid: duplicate",
        "value: &item [1, 2]\ncopy: *item",
        "!!python/object/apply:builtins.eval ['1 + 1']",
        "time: 2026-09-06",
        "value: .nan",
    ],
)
async def test_yaml_rejects_duplicate_alias_constructor_and_non_json_values(client, source):
    response = await convert(client, source="yaml", yaml=source)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_workflow"


async def test_yaml_parse_error_reports_location_without_echoing_source(client):
    response = await convert(client, source="yaml", yaml="secret: [private-source\n")
    assert response.status_code == 422
    assert response.json()["error"]["details"]["line"] >= 1
    assert "private-source" not in response.text


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_field",
        "both_binding_forms",
        "skip_without_output",
        "zero_loop_limit",
        "boolean_loop_initial",
        "invalid_schema",
    ],
)
async def test_malformed_workflow_structures_are_rejected(client, document, mutation):
    if mutation == "unknown_field":
        document["nodes"]["draft"]["shell"] = "unexpected"
    elif mutation == "both_binding_forms":
        document["nodes"]["draft"]["bindings"]["topic"]["value"] = "also literal"
    elif mutation == "skip_without_output":
        document["nodes"]["score"]["on_error"] = {"mode": "skip"}
    elif mutation == "zero_loop_limit":
        document["loops"][0]["max_iterations"] = 0
    elif mutation == "boolean_loop_initial":
        document["loops"][0]["initial"] = False
    else:
        document["input_schema"] = {"type": "not-a-json-schema-type"}
    assert (await convert(client, document)).status_code == 422


@pytest.mark.parametrize("limit,value", [("max_depth", 2), ("max_items", 3)])
async def test_document_structure_limits_apply_to_yaml_and_graph(
    app, client, document, limit, value
):
    setattr(app.state.workflow_conversion, limit, value)
    assert (await convert(client, document)).status_code == 413
    assert (await convert(client, source="yaml", yaml=yaml.safe_dump(document))).status_code == 413


async def test_extra_source_fields_produce_a_visible_diagnostic(client, document):
    response = await convert(client, document, yaml="ignored text")
    assert response.status_code == 200
    assert response.json()["diagnostics"][1]["code"] == "unused_conversion_fields"
    assert response.json()["diagnostics"][1]["details"]["fields"] == ["yaml"]


async def test_conversation_inference_is_not_faked(client):
    from tests.session_seeds import seed_session

    session = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "source-session"},
    )
    assert session.status_code == 201
    response = await convert(client, source="conversation", session_id=session.json()["id"])
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


async def test_document_parsing_does_not_block_health_requests(client, document, monkeypatch):
    from zeekagent.adapters.engines.runtime.execution.internal.application import (
        workflow_conversion as workflow_conversion,
    )

    started, release = Event(), Event()
    original = workflow_conversion.parse_yaml

    def parse(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(workflow_conversion, "parse_yaml", parse)
    pending = asyncio.create_task(convert(client, source="yaml", yaml=yaml.safe_dump(document)))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        response = await asyncio.wait_for(client.get("/api/v1/health"), 1)
        assert response.status_code == 200
    finally:
        release.set()
    assert (await pending).status_code == 200


def test_document_parse_limits_are_configurable_from_environment(monkeypatch):
    monkeypatch.setenv("ZEEK_MAX_DOCUMENT_DEPTH", "20")
    monkeypatch.setenv("ZEEK_MAX_DOCUMENT_ITEMS", "20000")
    settings = AppSettings.from_environment()
    assert settings.max_document_depth == 20
    assert settings.max_document_items == 20000
