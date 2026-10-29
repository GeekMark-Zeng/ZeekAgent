"""Native JSONLogic runs only the confirmed typed condition profile."""

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.execution.internal.integrations.workflow_conditions import compile_condition

SCHEMA = {
    "type": "object",
    "properties": {
        "input": {
            "type": "object",
            "properties": {
                "flag": {"type": "boolean"},
                "count": {"type": "integer"},
                "items": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["flag", "count", "items"],
        },
        "state": {"type": "object"},
    },
    "required": ["input", "state"],
}


def test_nested_native_if_uses_strict_boolean_conditions():
    condition = compile_condition(
        {"if": [{"var": "/input/flag"}, {">=": [{"var": "/input/count"}, 2]}, False]},
        SCHEMA,
        64,
        1000,
    )
    assert (
        condition.evaluate({"input": {"flag": True, "count": 3, "items": []}, "state": {}}) is True
    )
    assert (
        condition.evaluate({"input": {"flag": False, "count": 3, "items": []}, "state": {}})
        is False
    )


@pytest.mark.parametrize(
    "expression",
    [
        {"==": [True, 1]},
        {"if": [1, True, False]},
        {"and": [True, False]},
        {"map": [[1], {"var": ""}]},
        {"var": "/input/flag@1"},
        {"var": "/input/%66lag"},
        {"var": "/input/items/-1"},
        {"var": "/input/items/01"},
        {"var": "/nodes/other/output"},
        {"var": "/input/count"},
        {"==": [{"var": "/input/flag"}, {"var": "/input/count"}]},
    ],
)
def test_unsupported_or_implicitly_coercing_conditions_are_rejected(expression):
    with pytest.raises(ServiceError):
        compile_condition(expression, SCHEMA, 64, 1000)


def test_native_array_lookup_is_nonnegative_and_missing_data_is_an_error():
    condition = compile_condition({">": [{"var": "/input/items/0"}, 0]}, SCHEMA, 64, 1000)
    assert (
        condition.evaluate({"input": {"flag": True, "count": 0, "items": [2]}, "state": {}}) is True
    )
    with pytest.raises(ServiceError):
        condition.evaluate({"input": {"flag": True, "count": 0, "items": []}, "state": {}})
