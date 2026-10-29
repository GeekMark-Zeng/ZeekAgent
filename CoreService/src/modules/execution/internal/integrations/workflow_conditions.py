"""Use native JSONLogic operators behind strict boolean and field-access checks."""

from dataclasses import dataclass
from typing import Any

from jsonlogic import JSONLogicExpression
from jsonlogic.core import Operator
from jsonlogic.evaluation import evaluate
from jsonlogic.json_schema import from_value
from jsonlogic.json_schema.types import (
    BooleanType,
    IntegerType,
    NullType,
    NumberType,
    StringType,
    UnionType,
)
from jsonlogic.operators import operator_registry
from jsonlogic.registry import OperatorRegistry
from jsonlogic.typechecking import typecheck

from zeekagent.modules.execution.internal.application.workflow_schemas import (
    invalid,
    pointer_parts,
    validate_value,
)

ALLOWED_OPERATORS = ("var", "==", "!=", ">", ">=", "<", "<=", "if")


def kinds(value: Any) -> set[str]:
    if isinstance(value, UnionType):
        return set().union(*(kinds(item) for item in value.types))
    if isinstance(value, BooleanType):
        return {"boolean"}
    if isinstance(value, (IntegerType, NumberType)):
        return {"number"}
    if isinstance(value, StringType):
        return {"string"}
    if isinstance(value, NullType):
        return {"null"}
    return {"unsupported"}


@dataclass(frozen=True)
class WorkflowCondition:
    operator: Operator
    data_schema: dict[str, Any]

    def evaluate(self, data: dict[str, Any]) -> bool:
        validate_value(self.data_schema, data, "/condition/data")
        try:
            result = evaluate(
                self.operator,
                data,
                data_schema=self.data_schema,
                settings={"variable_casts": {}, "literal_casts": []},
            )
        except Exception as error:
            raise invalid(
                "Condition input is missing or cannot be evaluated.", "/condition"
            ) from error
        if not isinstance(result, bool):
            raise invalid("Workflow conditions must return a boolean.", "/condition")
        return result


def compile_condition(
    expression: dict[str, Any],
    data_schema: dict[str, Any],
    max_depth: int,
    max_items: int,
) -> WorkflowCondition:
    registry = OperatorRegistry()
    for name in ALLOWED_OPERATORS:
        registry.register(name, operator_registry.get(name))
    remaining = max_items

    def inspect(value: Any, depth: int) -> Any:
        nonlocal remaining
        remaining -= 1
        if depth > max_depth or remaining < 0:
            raise invalid("Workflow condition complexity exceeded its limit.", "/condition")
        if not isinstance(value, dict):
            if isinstance(value, list):
                raise invalid(
                    "Comparisons require scalar operands in the V1 profile.", "/condition"
                )
            return from_value(value, {})
        if len(value) != 1 or next(iter(value)) not in ALLOWED_OPERATORS:
            raise invalid("Unsupported workflow condition operator.", "/condition")
        name, arguments = next(iter(value.items()))
        args = arguments if isinstance(arguments, list) else [arguments]
        if name == "var":
            if (
                len(args) != 1
                or not isinstance(args[0], str)
                or any(char in args[0] for char in "%@")
            ):
                raise invalid("Variables require one static, unencoded JSON Pointer.", "/condition")
            try:
                parts = pointer_parts(args[0])
            except ValueError:
                raise invalid("Invalid condition JSON Pointer.", "/condition") from None
            if parts[0] not in {"input", "state"}:
                raise invalid("Conditions can access only input and State.", "/condition")
            current = data_schema
            for part in parts:
                schema_type = current.get("type")
                if (
                    schema_type == "array"
                    or isinstance(schema_type, list)
                    and "array" in schema_type
                ):
                    if not part.isascii() or not part.isdigit() or str(int(part)) != part:
                        raise invalid(
                            "Array indices must be canonical nonnegative integers.", "/condition"
                        )
                    current = current.get("items", {})
                else:
                    current = current.get("properties", {}).get(part, {})
        else:
            types = [kinds(inspect(item, depth + 1)) for item in args]
            if name == "if":
                if (
                    len(args) < 3
                    or len(args) % 2 != 1
                    or any(kind != {"boolean"} for kind in types[:-1:2])
                ):
                    raise invalid(
                        "Every if condition must be boolean and have an explicit fallback.",
                        "/condition",
                    )
            elif len(args) != 2 or any("unsupported" in kind for kind in types):
                raise invalid(
                    "Comparisons require two statically typed scalar operands.", "/condition"
                )
            elif ("boolean" in types[0] and "number" in types[1]) or (
                "number" in types[0] and "boolean" in types[1]
            ):
                raise invalid(
                    "Boolean and numeric values cannot be mixed in comparisons.", "/condition"
                )
        try:
            operator = JSONLogicExpression.from_json(value).as_operator_tree(registry)
            result, diagnostics = typecheck(
                operator, data_schema, settings={"variable_casts": {}, "literal_casts": {}}
            )
        except Exception as error:
            raise invalid("The condition cannot be typechecked.", "/condition") from error
        if diagnostics:
            raise invalid("The condition has incompatible or unresolved input types.", "/condition")
        return result

    if kinds(inspect(expression, 0)) != {"boolean"}:
        raise invalid("Workflow conditions must return a boolean.", "/condition")
    return WorkflowCondition(
        JSONLogicExpression.from_json(expression).as_operator_tree(registry), data_schema
    )
