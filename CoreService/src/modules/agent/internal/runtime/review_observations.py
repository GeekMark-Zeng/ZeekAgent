"""Compare observed validation outcomes without treating new process IDs as progress."""

import json
import re
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from zeekagent.domain.serialization import canonical_json

VALIDATION_TOOLS = frozenset({"run_validation", "run_browser"})
PROCESS_METADATA = frozenset(
    {
        "id",
        "process_id",
        "operation_id",
        "job_id",
        "attempt_id",
        "version",
        "created_at",
        "updated_at",
        "started_at",
        "finished_at",
        "output_cursor",
        "validation_snapshot_id",
        "before_snapshot_id",
        "after_snapshot_id",
        "stdout_artifact_id",
        "stderr_artifact_id",
        "command_digest",
    }
)


def digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", value) is not None


def validation_observation(message: ToolMessage) -> ToolMessage:
    try:
        value = json.loads(message.text)
    except (ValueError, TypeError):
        return message
    if (
        not isinstance(value, dict)
        or value.get("status") != "exited"
        or value.get("termination_reason") not in {"completed", "error"}
        or type(value.get("exit_code")) is not int
        or value["exit_code"] == 0
        or not digest(value.get("validation_snapshot_digest"))
    ):
        return message
    # Fresh successful executions may be intentional stability trials, not stalled retries.
    browser = value.get("browser")
    complete_browser = (
        isinstance(browser, dict)
        and browser.get("backend") == "playwright_sdk"
        and isinstance(browser.get("steps"), list)
        and not browser.get("report_truncated")
    )
    for stream in ("stdout", "stderr"):
        if stream == "stdout" and complete_browser:
            continue
        if value.get(stream + "_artifact_id") is not None and (
            not isinstance(value.get(stream), str) or value.get(stream + "_truncated") is not False
        ):
            # Matching previews cannot establish unchanged complete output.
            return message
    projected = deepcopy({key: item for key, item in value.items() if key not in PROCESS_METADATA})
    reference = projected.get("scenario_reference")
    if isinstance(reference, dict) and digest(reference.get("digest")):
        reference.pop("process_id", None)
    if complete_browser:
        for step in projected["browser"]["steps"]:
            if not isinstance(step, dict):
                continue
            for field in ("snapshots", "artifacts"):
                for artifact in step.get(field, []):
                    if isinstance(artifact, dict) and digest(artifact.get("digest")):
                        # Keep content hashes, including images; only presentation IDs vary.
                        artifact.pop("artifact_id", None)
    return message.model_copy(update={"content": canonical_json(projected)})


def schema_failure(message: ToolMessage) -> str | None:
    """Compare rejected pre-dispatch envelopes, independently of scenario step positions."""
    if message.status != "error" or not message.text.startswith("Invalid tool arguments:\n"):
        return None
    errors = []
    for line in message.text.splitlines():
        if not line.startswith("- "):
            continue
        path, separator, detail = line[2:].partition(":")
        if not separator:
            return None
        path = re.sub(r"(?<=\.)\d+(?=\.|$)", "*", path)
        errors.append(path + ":" + detail)
    return canonical_json({"schema_failures": "\n".join(sorted(set(errors)))}) if errors else None


def review_observations(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    calls: dict[str, tuple[str, int]] = {}
    projected: list[BaseMessage] = []
    for message in messages:
        if isinstance(message, AIMessage):
            calls.update(
                {
                    call["id"]: (call["name"], len(projected))
                    for call in message.tool_calls
                    if call["id"]
                }
            )
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            name, owner = calls[message.tool_call_id]
            if name in VALIDATION_TOOLS:
                failure = schema_failure(message)
                if failure is not None:
                    assistant = projected[owner]
                    assert isinstance(assistant, AIMessage)
                    projected[owner] = assistant.model_copy(
                        update={
                            "tool_calls": [
                                {**call, "args": {"schema_failure": failure}}
                                if call["id"] == message.tool_call_id
                                else call
                                for call in assistant.tool_calls
                            ]
                        }
                    )
                    message = message.model_copy(update={"content": failure})
                else:
                    message = validation_observation(message)
        projected.append(message)
    return projected
