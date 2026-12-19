"""Rank ready assignments without turning the durable queue into waiting workers."""

from collections import deque

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.modules.storage.api.agent_task_repository import TaskHeader


class ReadyTaskOrder:
    """Prefer dependency progress while bounding repeated overtaking of ready work."""

    max_deferrals = 3

    def __init__(self) -> None:
        self.deferrals: dict[str, int] = {}

    @staticmethod
    def priorities(tasks: tuple[TaskHeader, ...]) -> dict[str, tuple[int, int]]:
        """Score the live dependency graph once per refill, excluding resolved history."""
        active = [task for task in tasks if task.status not in {"accepted", "cancelled"}]
        indices = {task.id: index for index, task in enumerate(active)}
        descendants: dict[str, set[str]] = {task.id: set() for task in active}
        for task in active:
            for dependency in task.dependencies:
                if dependency in descendants:
                    descendants[dependency].add(task.id)

        parents: dict[str, set[str]] = {task.id: set() for task in active}
        for parent, children in descendants.items():
            for child in children:
                parents[child].add(parent)
        remaining = {identifier: len(children) for identifier, children in descendants.items()}
        leaves = deque(identifier for identifier, count in remaining.items() if count == 0)
        depths = dict.fromkeys(descendants, 0)
        # A bitset counts shared descendants once without one Python set per transitive edge.
        reachable = dict.fromkeys(descendants, 0)
        # Admission references existing tasks only, so the graph is acyclic. Iterative reduction
        # also keeps ranking bounded if a corrupt persisted graph contains a cycle.
        while leaves:
            child = leaves.popleft()
            for parent in parents[child]:
                depths[parent] = max(depths[parent], depths[child] + 1)
                reachable[parent] |= (1 << indices[child]) | reachable[child]
                remaining[parent] -= 1
                if remaining[parent] == 0:
                    leaves.append(parent)
        return {
            identifier: (depths[identifier], mask.bit_count())
            for identifier, mask in reachable.items()
        }

    def next_ready(
        self, priorities: dict[str, tuple[int, int]], ready: list[AgentTask]
    ) -> AgentTask:
        # Ready is already in creation order. Ties and overdue tasks preserve that order.
        for task in ready:
            if self.deferrals.get(task.id, 0) >= self.max_deferrals:
                return task
        return max(ready, key=lambda task: priorities[task.id])

    def admitted(self, identifier: str, ready: list[AgentTask]) -> None:
        self.deferrals = {
            task.id: self.deferrals.get(task.id, 0) + 1 for task in ready if task.id != identifier
        }
