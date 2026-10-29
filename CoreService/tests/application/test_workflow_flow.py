"""Control-flow validation prevents skipped-output reads and deadlocked joins."""

from copy import deepcopy

import pytest

from tests.api.test_workflow_conversion import document as document
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_validation import validate_local


def validate(document, max_items=100_000):
    return validate_local(WorkflowDocument.model_validate(document), 64, max_items)


def test_complete_example_accepts_a_bounded_revision_loop(document):
    result = validate(document)
    assert result.outputs["summarize"]["properties"]["text"]["type"] == "string"


def test_binding_cannot_read_a_future_output_with_a_compatible_type(document):
    document["nodes"]["score"]["bindings"]["text"] = {"from": "/nodes/format/output/text"}
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/score/bindings/text"


@pytest.fixture
def diamond(document):
    left = deepcopy(document["nodes"]["draft"])
    left["bindings"] = {"topic": {"value": "topic"}}
    join = deepcopy(document["nodes"]["score"])
    join["bindings"] = {"text": {"value": "ready"}}
    join.pop("on_error")
    join["join"] = "any"
    document.update(
        nodes={
            "route": {
                "type": "branch",
                "input_schema": {"type": "object"},
                "bindings": {},
                "rules": [{"when": {"==": [1, 1]}, "to": "left"}],
                "default_to": "right",
            },
            "left": left,
            "right": deepcopy(left),
            "join": join,
        },
        entry="route",
        loops=[],
        reducers={},
        edges=[
            {"from": "left", "to": "join"},
            {"from": "right", "to": "join"},
            {"from": "join", "to": "END"},
        ],
        output_bindings={"text": {"value": "done"}},
    )
    return document


def test_mutually_exclusive_paths_can_join_any(diamond):
    assert validate(diamond).document.nodes["join"].join == "any"


def test_mutually_exclusive_paths_cannot_join_all(diamond):
    diamond["nodes"]["join"]["join"] = "all"
    with pytest.raises(ServiceError) as error:
        validate(diamond)
    assert error.value.details["path"] == "/nodes/join/join"


def test_join_any_cannot_read_an_output_from_only_one_predecessor(diamond):
    diamond["nodes"]["join"]["bindings"]["text"] = {"from": "/nodes/left/output/text"}
    with pytest.raises(ServiceError) as error:
        validate(diamond)
    assert error.value.details["path"] == "/nodes/join/bindings/text"


def test_final_bindings_cannot_read_a_skipped_branch(diamond):
    diamond["output_bindings"]["text"] = {"from": "/nodes/left/output/text"}
    with pytest.raises(ServiceError) as error:
        validate(diamond)
    assert error.value.details["path"] == "/output_bindings/text"


@pytest.fixture
def parallel(diamond):
    start = deepcopy(diamond["nodes"]["left"])
    diamond["nodes"]["route"] = start
    diamond["edges"].extend([{"from": "route", "to": "left"}, {"from": "route", "to": "right"}])
    diamond["nodes"]["join"]["join"] = "all"
    return diamond


def test_parallel_join_all_can_read_both_completed_outputs(parallel):
    parallel["nodes"]["join"]["bindings"]["text"] = {"from": "/nodes/left/output/text"}
    assert validate(parallel).document.nodes["join"].join == "all"


def test_parallel_replace_writers_are_rejected(parallel):
    for name in ("left", "right"):
        parallel["nodes"][name]["state_writes"] = {"reports": {name: {"value": name}}}
    with pytest.raises(ServiceError) as error:
        validate(parallel)
    assert error.value.details["path"] == "/reducers/reports"
    parallel["reducers"] = {"reports": {"kind": "merge_disjoint"}}
    assert validate(parallel).document.reducers["reports"].kind == "merge_disjoint"


def test_serial_replace_writers_remain_valid(document):
    document["nodes"]["draft"]["state_writes"] = {"reports": {"first": {"value": "first"}}}
    document["reducers"] = {}
    assert validate(document).document.reducers == {}


def test_unreachable_node_is_not_silently_saved(document):
    document["nodes"]["unused"] = deepcopy(document["nodes"]["draft"])
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/nodes/unused"


def test_execution_requires_an_end_or_declared_loop_continuation(document):
    document["edges"] = [edge for edge in document["edges"] if edge["to"] != "END"]
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/edges"


def test_crossing_loops_are_rejected(document):
    document["nodes"]["format"]["join"] = "any"
    document["nodes"]["score"]["join"] = "any"
    document["edges"].append({"from": "format", "to": "score"})
    document["loops"].append(
        {
            "id": "crossing",
            "counter": "other_iteration",
            "entry": "score",
            "back_edge": {"from": "format", "to": "score"},
            "max_iterations": 2,
        }
    )
    with pytest.raises(ServiceError) as error:
        validate(document)
    assert error.value.details["path"] == "/loops"


def test_control_flow_scenarios_are_bounded_before_enumeration(diamond):
    from zeekagent.modules.execution.internal.application.workflow_flow import WorkflowFlow

    with pytest.raises(ServiceError) as error:
        WorkflowFlow(WorkflowDocument.model_validate(diamond), 1).validate()
    assert error.value.code == ErrorCode.PAYLOAD_TOO_LARGE
