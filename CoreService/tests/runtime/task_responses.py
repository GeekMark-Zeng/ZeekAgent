"""Model fixtures coordinate real generic tasks through their public tools."""

import json

from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream


async def settle_tasks(execution, payload):
    """Inspect and acknowledge bounded task results before emitting a fixture conclusion."""
    if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
        return chat_stream()
    _, driver, *_ = execution
    entries = (
        list(driver.task_scheduler.entries.values()) if hasattr(driver, "task_scheduler") else []
    )
    if not entries:
        return chat_stream()
    service = entries[-1]
    cursor = 0
    while True:
        tasks = await service.coordinator.repository.list()
        if not any(task.status in {"queued", "running", "cancelling"} for task in tasks):
            break
        cursor = (await service.coordinator.wait(cursor, 5))["cursor"]
    pending = [
        task for task in tasks if task.managed_by != "verification" and task.status != "accepted"
    ]
    if not pending:
        return chat_stream()
    task = pending[0]
    if task.status == "unknown":
        return chat_stream()
    observed = json.dumps([item for item in payload["messages"] if item["role"] == "tool"])
    if task.invocation_id and task.invocation_id not in observed:
        return tool_stream([("get_agent_tasks", {"task_ids": [task.id]})])
    action = (
        "accept" if task.status == "succeeded" or task.result.get("main_takeover") else "takeover"
    )
    return tool_stream(
        [
            (
                "reply_agent_task",
                {
                    "task_id": task.id,
                    "expected_revision": task.revision,
                    "action": action,
                },
            )
        ]
    )
