"""Rank ready assignments without turning the durable queue into waiting workers."""

from collections import deque

from zeekagent.domain.agent_tasks import AgentTask


class ReadyTaskOrder:
    """Prefer dependency progress while bounding repeated overtaking of ready work."""

    max_deferrals = 3

    def __init__(self) -> None:
        self.deferrals: dict[str, int] = {}

    def rank(self, tasks: list[AgentTask], ready: list[AgentTask]) -> list[AgentTask]:
        chronological = {task.id: index for index, task in enumerate(tasks)}
        descendants: dict[str, set[str]] = {task.id: set() for task in tasks}
        for task in tasks:
            if task.status in {"accepted", "cancelled"}:
                continue
            for dependency in task.contract.depends_on:
                if dependency in descendants:
                    descendants[dependency].add(task.id)

        parents: dict[str, set[str]] = {task.id: set() for task in tasks}
        for parent, children in descendants.items():
            for child in children:
                parents[child].add(parent)
        remaining = {identifier: len(children) for identifier, children in descendants.items()}
        leaves = deque(identifier for identifier, count in remaining.items() if count == 0)
        depths = dict.fromkeys(descendants, 0)
        reachable: dict[str, set[str]] = {identifier: set() for identifier in descendants}
        # Admission references existing tasks only, so the graph is acyclic. Iterative reduction
        # also keeps ranking bounded if a corrupt persisted graph contains a cycle.
        while leaves:
            child = leaves.popleft()
            for parent in parents[child]:
                depths[parent] = max(depths[parent], depths[child] + 1)
                reachable[parent].update({child, *reachable[child]})
                remaining[parent] -= 1
                if remaining[parent] == 0:
                    leaves.append(parent)
        return sorted(
            ready,
            key=lambda task: (
                self.deferrals.get(task.id, 0) < self.max_deferrals,
                chronological[task.id]
                if self.deferrals.get(task.id, 0) >= self.max_deferrals
                else -depths[task.id],
                -len(reachable[task.id]),
                chronological[task.id],
            ),
        )

    def admitted(self, identifier: str, ready: list[AgentTask]) -> None:
        self.deferrals = {
            task.id: self.deferrals.get(task.id, 0) + 1 for task in ready if task.id != identifier
        }
