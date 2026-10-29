"""Workflow binding validation rejects incompatible values before resource compilation."""

import pytest

from tests.api.test_workflow_conversion import document as document
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_bindings import WorkflowBindings
from zeekagent.modules.execution.internal.application.workflow_types import accepts, select


def validate(document):
    WorkflowBindings(WorkflowDocument.model_validate(document), 64, 100_000).validate()


def test_document_example_has_compatible_cross_node_and_state_bindings(document):
    validate(document)


@pytest.mark.parametrize(
    ("pointer", "reason"),
    [
        ("/nodes/missing/output/text", "missing node"),
        ("/nodes/draft/output/absent", "missing field"),
        ("/nodes/draft/input/text", "private node state"),
        ("/output/text", "output outside State writes"),
        ("/input/~2invalid", "invalid escape"),
    ],
)
def test_unknown_or_unavailable_reference_is_rejected(document, pointer, reason):
    document["nodes"]["score"]["bindings"]["text"] = {"from": pointer}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.code == ErrorCode.INVALID_WORKFLOW, reason
    assert error.value.details["path"] == "/nodes/score/bindings/text"


def test_a_number_cannot_feed_a_string_input(document):
    document["nodes"]["score"]["bindings"]["text"] = {"value": 123}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/score/bindings"


def test_missing_required_input_is_rejected(document):
    document["nodes"]["score"]["bindings"] = {}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/score/bindings"


def test_state_write_is_checked_against_destination_type(document):
    document["nodes"]["summarize"]["state_writes"]["reports"]["summary"] = {"value": 7}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/summarize/state_writes/reports"


def test_final_output_binding_cannot_weaken_constraints(document):
    document["output_schema"] = {
        "type": "object",
        "properties": {"text": {"type": "string", "minLength": 5}},
        "required": ["text"],
    }
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/output_bindings"


def test_approval_decision_must_be_a_required_boolean(document):
    document["nodes"]["approve"]["output_schema"] = {
        "type": "object",
        "properties": {"approved": {"type": "boolean"}},
    }
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/approve/decision_field"


def test_branch_output_is_the_fixed_native_route_shape(document):
    document["nodes"]["route"]["output_schema"] = {"type": "string"}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/route/output_schema"


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ({"type": "integer"}, {"type": "number"}, True),
        ({"type": "number"}, {"type": "integer"}, False),
        ({"const": True}, {"const": 1}, False),
        ({"const": 1}, {"const": True}, False),
        ({"enum": [1, 2]}, {"type": "integer", "minimum": 1}, True),
        ({"enum": [0, 1]}, {"type": "integer", "minimum": 1}, False),
        ({"type": ["string", "null"]}, {"type": "string"}, False),
        ({"type": "string", "minLength": 5}, {"type": "string", "minLength": 4}, True),
        ({"type": "number", "minimum": 1}, {"type": "number", "exclusiveMinimum": 1}, False),
        ({"type": "number", "exclusiveMinimum": 1}, {"type": "number", "minimum": 1}, True),
        ({"type": "number", "maximum": 1}, {"type": "number", "exclusiveMaximum": 1}, False),
        (
            {"type": "array", "items": {"type": "integer"}},
            {"type": "array", "items": {"type": "number"}},
            True,
        ),
        ({"type": "array"}, {"type": "array", "uniqueItems": True}, False),
        ({"type": "array", "maxItems": 1}, {"type": "array", "uniqueItems": True}, True),
        ({"type": "object"}, {"type": "object", "additionalProperties": False}, False),
        ({"type": "object", "additionalProperties": False}, {"type": "object"}, True),
        (
            {"type": "object", "properties": {"id": {"type": "string"}}},
            {"type": "object", "required": ["id"]},
            False,
        ),
    ],
)
def test_schema_inclusion_preserves_json_types_and_constraints(source, target, expected):
    assert accepts(source, target) is expected


@pytest.mark.parametrize("index", ["01", "-1", "-", "2", "\u0660"])
def test_array_pointer_requires_canonical_in_range_index(index):
    with pytest.raises(ServiceError):
        select({"type": "array", "items": {"type": "string"}, "maxItems": 2}, [index], "/binding")


def test_pointer_can_select_declared_map_values_and_escaped_property(document):
    document["input_schema"]["properties"] = {"a/b~c": {"type": "string", "minLength": 1}}
    document["input_schema"].pop("$ref", None)
    document["input_schema"]["type"] = "object"
    document["nodes"]["draft"]["bindings"]["topic"] = {"from": "/input/a~1b~0c"}
    validate(document)


@pytest.mark.parametrize(
    ("schema", "reducer"),
    [
        ({"type": "string"}, {"kind": "merge_disjoint"}),
        ({"type": "object"}, {"kind": "unique_by_id"}),
        ({"type": "array", "items": {"type": "string"}}, {"kind": "unique_by_id"}),
        (
            {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "boolean"}},
                    "required": ["id"],
                },
            },
            {"kind": "unique_by_id"},
        ),
    ],
)
def test_reducer_requires_a_compatible_state_field(document, schema, reducer):
    document["state_schema"]["properties"]["reports"] = schema
    document["reducers"]["reports"] = reducer
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/reducers/reports"
