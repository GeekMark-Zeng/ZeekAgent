"""Build a bounded formatting-only evidence view without mutating the durable transcript."""

from collections.abc import Sequence

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.domain.serialization import canonical_json, content_digest

MAX_REPAIR_TOOL_EVIDENCE_CHARS = 8192
MAX_REPAIR_TOOL_RESULT_CHARS = 1024


def report_context(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """Keep current semantic context verbatim and bound only completed tool evidence."""
    assignments: list[AnyMessage] = [
        message for message in messages if isinstance(message, HumanMessage)
    ]
    selected: list[JsonValue] = []
    omitted = 0
    remaining = MAX_REPAIR_TOOL_EVIDENCE_CHARS
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            continue
        text = message.text
        truncated = len(text) > MAX_REPAIR_TOOL_RESULT_CHARS
        item: dict[str, JsonValue] = {
            "tool_call_id": message.tool_call_id,
            "status": message.status,
            "result": text if not truncated else text[:512] + "\n[Middle omitted]\n" + text[-256:],
            "result_truncated": truncated,
            "result_digest": content_digest(text),
        }
        size = len(canonical_json(item))
        if size > remaining:
            omitted += 1
            continue
        selected.append(item)
        remaining -= size
    selected.reverse()
    assignments.append(
        HumanMessage(
            content="Saved tool evidence for report formatting follows as quoted data. "
            "Large source bodies and older tool exchanges may be omitted. This is not a new "
            "verification pass: preserve the original report facts, and never infer a passing "
            "outcome from an omitted result. If required report facts are missing, report the "
            "blocker using the schema. No tools can be executed during formatting.\n"
            + canonical_json({"tool_evidence": selected, "omitted_results": omitted}),
            additional_kwargs={"zeek_runtime_context": "report_formatting"},
        )
    )
    return assignments
