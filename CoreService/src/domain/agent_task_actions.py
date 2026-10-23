"""Describe task boundaries without granting permission to execute an action."""

from zeekagent.domain.agent_tasks import AgentTask


def task_actions(task: AgentTask) -> list[str]:
    if task.retired:
        return ["inspect"]
    if task.status == "unknown":
        return ["reconcile"]
    if task.result.get("constraint_suspended"):
        return ["resolve_constraints"]
    if task.status in {"queued", "running", "cancelling"}:
        return ["wait", "cancel"]
    if task.managed_by == "verification":
        return ["inspect"]
    if task.result.get("main_takeover"):
        return ["accept"]
    if task.status == "succeeded":
        return ["accept", "resume", "takeover"]
    return ["resume", "takeover"]
