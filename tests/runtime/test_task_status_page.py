"""Status pages retain actionable tasks and expose terminal changes without full history."""

from tests.runtime.test_task_mailbox import assignment
from tests.runtime.test_task_mailbox import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scope import (
    ScopedTaskRepository,
)


async def test_default_status_excludes_accepted_history_but_delta_includes_acceptance(repository):
    old = await assignment(repository, "old")
    await repository.change(old.id, old.revision, status="accepted")
    active = await assignment(repository, "active")
    page = await repository.status_page()
    assert [task.id for task in page["tasks"]] == [active.id]
    active = await repository.change(active.id, active.revision, status="accepted")
    delta = await repository.status_page(after_cursor=page["cursor"])
    assert [(task.id, task.status) for task in delta["tasks"]] == [(active.id, "accepted")]
    assert not delta["has_more"]
    assert not (await repository.status_page(after_cursor=delta["cursor"]))["tasks"]


async def test_status_pagination_and_explicit_history_do_not_drop_tasks(repository):
    tasks = [await assignment(repository, str(index)) for index in range(4)]
    await repository.change(tasks[0].id, tasks[0].revision, status="accepted")
    first = await repository.status_page(include_completed=True, limit=2)
    second = await repository.status_page(
        include_completed=True, after_cursor=first["cursor"], limit=2
    )
    assert first["has_more"] and not second["has_more"]
    assert {task.id for task in [*first["tasks"], *second["tasks"]]} == {task.id for task in tasks}


async def test_node_status_page_cannot_reveal_siblings(repository):
    first = await assignment(repository, "node-one")
    second = await assignment(repository, "node-two")
    await repository.change(
        first.id, first.revision, execution_binding={"parent_invocation_id": "node-one"}
    )
    await repository.change(
        second.id, second.revision, execution_binding={"parent_invocation_id": "node-two"}
    )
    page = await ScopedTaskRepository(repository, "node-one").status_page(include_completed=True)
    assert [task.id for task in page["tasks"]] == [first.id]


async def test_node_event_limit_applies_after_scoping_and_does_not_advance_for_a_sibling(
    repository,
):
    sibling = await assignment(repository, "sibling")
    own = await assignment(repository, "own")
    for task in (sibling, own):
        await repository.change(
            task.id,
            task.revision,
            execution_binding={"parent_invocation_id": task.logical_key},
            status="succeeded",
        )
    visible = ScopedTaskRepository(repository, "own")
    first = await visible.events(0, actionable=True, limit=1)
    assert [event["task_id"] for event in first["events"]] == [own.id]
    assert first["cursor"] == first["events"][0]["cursor"]
    await repository.change(sibling.id, sibling.revision + 1, status="accepted")
    assert await visible.events(first["cursor"]) == {"events": [], "cursor": first["cursor"]}
