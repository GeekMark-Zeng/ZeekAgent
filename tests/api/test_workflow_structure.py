"""Confirmed workflow State, schema, and join rules reject ambiguous execution declarations."""

from copy import deepcopy

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_workflow_conversion import (
    app as app,
)
from tests.api.test_workflow_conversion import (
    client as client,
)
from tests.api.test_workflow_conversion import (
    convert,
)
from tests.api.test_workflow_conversion import (
    document as document,
)


async def test_explicit_initial_state_and_join_survive_conversion(client, document):
    document["state_schema"] = {
        "type": "object",
        "properties": {"count": {"type": "integer"}},
        "required": ["count"],
    }
    document["initial_state"] = {"count": 0}
    document["reducers"] = {}
    document["nodes"]["summarize"]["state_writes"] = {}
    document["nodes"]["format"]["join"] = "all"
    response = await convert(client, document, target="graph")
    assert response.status_code == 200, response.text
    assert_design_schema("WorkflowConversionResult", response.json())
    assert response.json()["document"]["initial_state"] == {"count": 0}
    assert response.json()["document"]["nodes"]["format"]["join"] == "all"


async def test_schema_default_does_not_supply_missing_initial_state(client, document):
    document["state_schema"] = {
        "type": "object",
        "properties": {"count": {"type": "integer", "default": 0}},
        "required": ["count"],
    }
    response = await convert(client, document)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["path"] == "/initial_state"


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "https://example.test/schema"},
        {"$ref": "file:///private/schema.json"},
        {"type": "string", "pattern": ".*"},
        {"anyOf": [{"type": "string"}, {"type": "number"}]},
        {"$ref": "#/$defs/missing"},
        {"$ref": "#"},
    ],
)
async def test_unsupported_or_unresolvable_schemas_are_rejected(client, document, schema):
    document["nodes"]["draft"]["output_schema"] = schema
    response = await convert(client, document)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_workflow"


async def test_indirect_recursive_definitions_are_rejected(client, document):
    document["$defs"].update(A={"$ref": "#/$defs/B"}, B={"$ref": "#/$defs/A"})
    assert (await convert(client, document)).status_code == 422


async def test_literal_ref_in_const_is_data_and_is_preserved(client, document):
    schema = {"type": "object", "const": {"$ref": "https://example.test/literal"}}
    document["nodes"]["draft"]["output_schema"] = schema
    response = await convert(client, document, target="graph")
    assert response.status_code == 200, response.text
    assert response.json()["document"]["nodes"]["draft"]["output_schema"] == schema


@pytest.mark.parametrize("join", [None, "all", "any"])
async def test_multiple_forward_predecessors_require_explicit_join(client, document, join):
    document["nodes"]["parallel"] = deepcopy(document["nodes"]["score"])
    document["edges"].extend(
        [{"from": "draft", "to": "parallel"}, {"from": "parallel", "to": "route"}]
    )
    if join is not None:
        document["nodes"]["route"]["join"] = join
    response = await convert(client, document)
    assert response.status_code == (422 if join is None else 200), response.text


@pytest.mark.parametrize(
    "writes",
    [
        {"reports": {"summary": "plain"}},
        {"reports": {"summary": {"from": "/output/text", "value": "both"}}},
        {"reports": {"summary": {"from": "/output/~2bad"}}},
        {"reports": {}},
    ],
)
async def test_state_write_leaves_require_unambiguous_bindings(client, document, writes):
    document["nodes"]["summarize"]["state_writes"] = writes
    assert (await convert(client, document)).status_code == 422


async def test_literal_binding_can_escape_an_object_named_from(client, document):
    value = {"from": "literal data"}
    document["nodes"]["summarize"]["state_writes"] = {"reports": {"summary": {"value": value}}}
    response = await convert(client, document, target="graph")
    assert response.status_code == 200
    assert (
        response.json()["document"]["nodes"]["summarize"]["state_writes"]["reports"]["summary"][
            "value"
        ]
        == value
    )


async def test_skip_replacement_must_match_output_schema(client, document):
    document["nodes"]["score"]["on_error"]["replacement_output"] = {"accepted": "false"}
    assert (await convert(client, document)).status_code == 422


async def test_unregistered_cycle_is_rejected(client, document):
    document["loops"] = []
    assert (await convert(client, document)).status_code == 422


async def test_a_forward_edge_cannot_be_mislabeled_as_a_loop_back_edge(client, document):
    document["nodes"]["route"]["default_to"] = "approve"
    document["loops"][0]["entry"] = "score"
    document["loops"][0]["back_edge"] = {"from": "draft", "to": "score"}
    assert (await convert(client, document)).status_code == 422
