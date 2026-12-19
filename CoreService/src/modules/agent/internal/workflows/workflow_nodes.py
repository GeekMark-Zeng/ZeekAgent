"""Native workflow tasks separate external execution from resumable result handling."""

from collections.abc import Callable
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.errors import GraphBubbleUp
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import Loop, SkipPolicy
from zeekagent.modules.agent.internal.workflows.workflow_values import (
    WorkflowNodeFailure,
    WorkflowTerminated,
    bind,
)
from zeekagent.modules.execution.api.workflow_bindings import WorkflowBindings
from zeekagent.modules.execution.api.workflow_conditions import compile_condition
from zeekagent.modules.execution.api.workflow_questions import resume_schema
from zeekagent.modules.execution.api.workflow_schemas import invalid, validate_value
from zeekagent.modules.execution.api.workflow_types import object_schema


def workflow_interrupt(payload: dict[str, Any]) -> Any:
    """Advertise the native resume schema while retaining service-side answer validation."""
    return interrupt(payload, response_schema=resume_schema(payload))


class WorkflowNodes:
    def __init__(
        self,
        bindings: WorkflowBindings,
        fields: dict[str, str],
        outputs: dict[str, str],
        outcomes: dict[str, str],
        counters: dict[str, str],
        max_depth: int,
        max_items: int,
    ) -> None:
        self.bindings = bindings
        self.fields = fields
        self.outputs = outputs
        self.outcomes = outcomes
        self.counters = counters
        self.conditions = {
            name: [
                compile_condition(
                    rule.when,
                    object_schema({"input": bindings.inputs[name], "state": bindings.state}),
                    max_depth,
                    max_items,
                )
                for rule in node.rules
            ]
            for name, node in bindings.document.nodes.items()
            if node.type == "branch"
        }

    def project(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "input": state["workflow_input"],
            "state": {
                name: state[channel] for name, channel in self.fields.items() if channel in state
            },
            "nodes": {
                name: {"output": state[channel]}
                for name, channel in self.outputs.items()
                if channel in state
            },
        }

    def execute(self, name: str, runnable: Runnable[Any, Any] | None) -> Callable[..., Any]:
        node = self.bindings.document.nodes[name]
        tree = {key: value.model_dump(by_alias=True) for key, value in node.bindings.items()}

        async def invoke(
            state: dict[str, Any], config: RunnableConfig, runtime: Runtime[Any]
        ) -> dict[str, Any]:
            info = runtime.execution_info
            assert info is not None
            try:
                roots = self.project(state)
                validate_value(self.bindings.state, roots["state"], "/state")
                values = bind(tree, roots, "/nodes/" + name + "/bindings")
                validate_value(self.bindings.inputs[name], values, "/nodes/" + name + "/input")
                if node.type == "branch":
                    selected = node.default_to
                    matched = False
                    for rule, condition in zip(node.rules, self.conditions[name], strict=True):
                        if condition.evaluate({"input": values, "state": roots["state"]}):
                            selected, matched = rule.to, True
                            break
                    output = {"matched": matched, "route": selected}
                elif node.type == "approval":
                    output = workflow_interrupt(
                        {
                            "type": "workflow_approval",
                            "node_id": name,
                            "invocation_id": info.task_id,
                            "prompt": node.prompt,
                            "input": values,
                            "response_schema": self.bindings.outputs[name],
                        }
                    )
                    validate_value(
                        self.bindings.outputs[name], output, "/nodes/" + name + "/output"
                    )
                    if output[node.decision_field] is False:
                        if node.on_reject == "terminate":
                            raise WorkflowTerminated(name, "Workflow approval was rejected.")
                        return {
                            self.outcomes[name]: {
                                "status": "rejected",
                                "output": output,
                                "invocation_id": info.task_id,
                            }
                        }
                else:
                    assert runnable is not None
                    output = await runnable.ainvoke(
                        {
                            "input": values,
                            "node_id": name,
                            "invocation_id": info.task_id,
                        },
                        config,
                    )
                validate_value(self.bindings.outputs[name], output, "/nodes/" + name + "/output")
                outcome = {"status": "succeeded", "output": output, "invocation_id": info.task_id}
            except (GraphBubbleUp, WorkflowTerminated):
                raise
            except (WorkflowNodeFailure, ServiceError) as error:
                if isinstance(error, ServiceError) and error.code != ErrorCode.INVALID_WORKFLOW:
                    raise
                outcome = {
                    "status": "failed",
                    "error": {"code": str(error.code), "message": error.message},
                    "invocation_id": info.task_id,
                }
            return {self.outcomes[name]: outcome}

        return invoke

    def complete(self, name: str) -> Callable[..., Any]:
        node = self.bindings.document.nodes[name]

        async def invoke(state: dict[str, Any], runtime: Runtime[Any]) -> dict[str, Any]:
            info = runtime.execution_info
            assert info is not None
            outcome = state[self.outcomes[name]]
            status = outcome["status"]
            if status == "succeeded":
                output = outcome["output"]
            elif status == "failed" and isinstance(node.on_error, SkipPolicy):
                output, status = node.on_error.replacement_output, "skipped"
            else:
                if (
                    status == "failed"
                    and node.on_error is not None
                    and node.on_error.mode == "terminate"
                ):
                    raise WorkflowTerminated(name, "Workflow node failed.")
                answer = workflow_interrupt(
                    {
                        "type": "workflow_node_pause",
                        "node_id": name,
                        "invocation_id": outcome["invocation_id"],
                        "status": status,
                        "error": outcome.get("error"),
                        "response_schema": self.bindings.outputs[name],
                        "actions": ["retry", "replace", "terminate"]
                        if status == "failed"
                        else ["retry", "terminate"],
                    }
                )
                if not isinstance(answer, dict) or answer.get("action") not in {
                    "retry",
                    "replace",
                    "terminate",
                }:
                    raise invalid("The workflow pause response is invalid.", "/resume")
                if answer["action"] == "terminate":
                    raise WorkflowTerminated(name, "The workflow was explicitly terminated.")
                if answer["action"] == "retry":
                    return {self.outcomes[name]: {**outcome, "status": "retry"}}
                if status == "rejected":
                    raise invalid("A rejected approval must be requested again.", "/resume")
                output, status = answer.get("output"), "replaced"
            validate_value(self.bindings.outputs[name], output, "/nodes/" + name + "/output")
            roots = {**self.project(state), "output": output}
            writes = bind(node.state_writes, roots, "/nodes/" + name + "/state_writes")
            updates = {self.fields[key]: value for key, value in writes.items()}
            updates[self.outputs[name]] = output
            updates[self.outcomes[name]] = {**outcome, "status": status, "output": output}
            updates["workflow_records"] = {
                info.task_id: {
                    "node_id": name,
                    "invocation_id": outcome["invocation_id"],
                    "status": status,
                    "output": output,
                    "iterations": {
                        key: state.get(channel, 0) for key, channel in self.counters.items()
                    },
                }
            }
            return updates

        return invoke

    def gate(self, loop: Loop) -> Callable[..., Any]:
        async def invoke(state: dict[str, Any]) -> dict[str, Any]:
            count = state.get(self.counters[loop.id], 0)
            if count >= loop.max_iterations:
                answer = workflow_interrupt(
                    {
                        "type": "workflow_loop_limit",
                        "loop_id": loop.id,
                        "iterations": count,
                        "max_iterations": loop.max_iterations,
                        "actions": ["continue_once", "terminate"],
                    }
                )
                if answer == {"action": "terminate"}:
                    raise WorkflowTerminated(loop.entry, "The loop was explicitly terminated.")
                if answer != {"action": "continue_once"}:
                    raise invalid(
                        "Loop continuation requires an explicit continue_once response.", "/resume"
                    )
            return {self.counters[loop.id]: count + 1}

        return invoke

    async def finish(self, state: dict[str, Any]) -> dict[str, Any]:
        roots = self.project(state)
        validate_value(self.bindings.state, roots["state"], "/state")
        output = bind(
            {
                key: value.model_dump(by_alias=True)
                for key, value in self.bindings.document.output_bindings.items()
            },
            roots,
            "/output_bindings",
        )
        validate_value(self.bindings.output, output, "/output")
        return {"workflow_output": output}
