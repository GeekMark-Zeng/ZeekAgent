"""Validate binding types without resolving or claiming to compile external resources."""

from typing import Any

from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_schemas import (
    SchemaProfile,
    invalid,
    pointer_parts,
)
from zeekagent.modules.execution.internal.application.workflow_types import (
    Schema,
    accepts,
    object_schema,
    select,
    types,
)

BRANCH_OUTPUT = object_schema({"matched": {"type": "boolean"}, "route": {"type": "string"}})


class WorkflowBindings:
    def __init__(self, document: WorkflowDocument, max_depth: int, max_items: int) -> None:
        self.document = document
        profile = SchemaProfile(document.definitions, max_depth, max_items)
        self.input = profile.resolve(document.input_schema, "/input_schema")
        self.output = profile.resolve(document.output_schema, "/output_schema")
        self.state = profile.resolve(document.state_schema, "/state_schema")
        self.inputs = {
            name: profile.resolve(node.input_schema, "/nodes/" + name + "/input_schema")
            for name, node in document.nodes.items()
        }
        self.outputs = {
            name: profile.resolve(node.output_schema, "/nodes/" + name + "/output_schema")
            if node.output_schema is not None
            else BRANCH_OUTPUT
            for name, node in document.nodes.items()
        }

    def validate(self) -> None:
        for path, schema in (
            ("/input_schema", self.input),
            ("/output_schema", self.output),
            ("/state_schema", self.state),
        ):
            self.require_object(schema, path)
        for key in self.document.initial_state:
            if key not in self.state.get("properties", {}):
                raise invalid(
                    "Initial State requires declared top-level fields.", "/initial_state/" + key
                )
        for key, reducer in self.document.reducers.items():
            path = "/reducers/" + key
            field_schema = select(self.state, [key], path)
            if reducer.kind == "merge_disjoint" and types(field_schema) != {"object"}:
                raise invalid("merge_disjoint requires an object State field.", path)
            if reducer.kind == "unique_by_id":
                if types(field_schema) != {"array"} or not isinstance(field_schema, dict):
                    raise invalid("unique_by_id requires an array State field.", path)
                item = field_schema.get("items", True)
                if not isinstance(item, dict) or types(item) != {"object"}:
                    raise invalid("unique_by_id requires object items.", path)
                identifier = select(item, [reducer.id_field], path)
                if reducer.id_field not in item.get("required", []) or not types(identifier) <= {
                    "string",
                    "integer",
                    "number",
                }:
                    raise invalid(
                        "unique_by_id requires a mandatory string or numeric identifier.", path
                    )
        for name, node in self.document.nodes.items():
            path = "/nodes/" + name
            self.require_object(self.inputs[name], path + "/input_schema")
            values = {
                key: binding.model_dump(by_alias=True) for key, binding in node.bindings.items()
            }
            self.require_type(
                self.tree(values, path + "/bindings"), self.inputs[name], path + "/bindings"
            )
            if node.type == "branch":
                self.require_type(BRANCH_OUTPUT, self.outputs[name], path + "/output_schema")
            if node.type == "approval":
                decision = select(
                    self.outputs[name], [node.decision_field], path + "/decision_field"
                )
                if types(decision) != {"boolean"} or node.decision_field not in self.outputs[
                    name
                ].get("required", []):
                    raise invalid(
                        "Approval output requires a mandatory boolean decision field.",
                        path + "/decision_field",
                    )
            writes = self.tree(node.state_writes, path + "/state_writes", output=self.outputs[name])
            for key, schema in writes["properties"].items():
                if key not in self.state.get("properties", {}):
                    raise invalid(
                        "State writes require declared top-level fields.",
                        path + "/state_writes/" + key,
                    )
                target = select(self.state, [key], path + "/state_writes/" + key)
                self.require_type(schema, target, path + "/state_writes/" + key)
        values = {
            key: binding.model_dump(by_alias=True)
            for key, binding in self.document.output_bindings.items()
        }
        self.require_type(self.tree(values, "/output_bindings"), self.output, "/output_bindings")

    def tree(
        self, values: dict[str, Any], path: str, *, output: Schema | None = None
    ) -> dict[str, Any]:
        properties: dict[str, Schema] = {}
        for key, value in values.items():
            child_path = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if set(value) == {"value"}:
                properties[key] = {"const": value["value"]}
            elif set(value) == {"from"}:
                properties[key] = self.reference(value["from"], child_path, output)
            else:
                properties[key] = self.tree(value, child_path, output=output)
        return object_schema(properties)

    def reference(self, pointer: str, path: str, output: Schema | None) -> Schema:
        try:
            parts = pointer_parts(pointer)
        except ValueError:
            raise invalid("Invalid binding JSON Pointer.", path) from None
        root, *tail = parts
        if root == "nodes":
            if len(tail) < 2 or tail[0] not in self.outputs or tail[1] != "output":
                raise invalid("A node binding must identify an existing node output.", path)
            return select(self.outputs[tail[0]], tail[2:], path)
        if root == "output" and output is not None:
            return select(output, tail, path)
        schema = {"input": self.input, "state": self.state}.get(root)
        if schema is None:
            raise invalid("This binding root is unavailable in the current scope.", path)
        return select(schema, tail, path)

    @staticmethod
    def require_type(source: Schema, target: Schema, path: str) -> None:
        if not accepts(source, target):
            raise invalid(
                "The binding schema does not guarantee the destination type and constraints.", path
            )

    @staticmethod
    def require_object(schema: Schema, path: str) -> None:
        if types(schema) != {"object"}:
            raise invalid(
                "Workflow input, output, and State bindings require object schemas.", path
            )
