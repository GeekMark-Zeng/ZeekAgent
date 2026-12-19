"""Private task reads retain a coherent view without monopolizing the live workspace."""

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_validation_parallelism import independent_write
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    candidate_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
    ObservedModelCall,
)
from zeekagent.adapters.engines.runtime.execution.internal.runtime.task_read_view import (
    TaskReadView,
)
from zeekagent.adapters.filesystem.internal.integrations.content_search import ContentSearch
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.domain.file_snapshots import FileManifest


@asynccontextmanager
async def private_tools(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await accept(runs, session)
    run = await runs.claim("private-reads")
    # This fixture starts below the intent graph; resolve its initial input just as
    # normal run preparation does before exercising unrelated read/write locking.
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        apply_proposal,
        read_scope,
        scope_id,
    )
    from zeekagent.domain.task_constraints import TaskConstraintProposal

    async with runs.database.transaction() as transaction:
        scope = await read_scope(transaction.connection, scope_id(run))
        if scope is not None and scope.pending:
            await apply_proposal(
                transaction.connection,
                scope,
                TaskConstraintProposal(
                    action="keep",
                    evidence="",
                    write_scope=None,
                    release_ids=[],
                    question="",
                ),
            )
    views = []
    tools = []
    for label in ("first", "second"):
        invocation = await driver.journal.begin_invocation(run.id, run.generation, label)
        observer = ModelObserver(driver.journal, invocation.id)
        middleware = FileToolMiddleware(
            run,
            await runs.configuration(run.id),
            driver.settings,
            observer,
            GraphEventProjection(observer),
            driver.processes,
            driver.credentials,
        )
        await middleware.prepare()
        store = middleware.mutations.writes.store
        baseline = FileManifest(files=(store.put_file("file.txt", b"copy content"),))
        view = TaskReadView(middleware.files, store, baseline, ["file.txt"], CaptureControl(10))
        middleware.read_view = view
        views.append(view)
        tools.append(middleware)
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    original_search = ContentSearch.search

    def search(self, request, control):
        if self.files.root == views[0].files.root:
            loop.call_soon_threadsafe(entered.set)
            while not release.wait(0.01):
                control.check()
        return original_search(self, request, control)

    monkeypatch.setattr(ContentSearch, "search", search)
    search_task = asyncio.create_task(invoke(tools[0], "search_content", {"pattern": "content"}))
    waiting = asyncio.create_task(entered.wait())
    try:
        done, _ = await asyncio.wait(
            {waiting, search_task}, timeout=5, return_when=asyncio.FIRST_COMPLETED
        )
        if search_task in done:
            await search_task
        assert waiting in done, "Search did not reach its private input."
        yield tools, search_task, release
    finally:
        release.set()
        waiting.cancel()
        await asyncio.gather(search_task, return_exceptions=True)
        for view in views:
            view.close()


async def invoke(tools, name, arguments):
    identifier = str(uuid4())
    call = {"id": identifier, "name": name, "args": arguments, "type": "tool_call"}
    attempt = await tools.journal.begin_attempt(
        tools.observer.invocation_id, identifier, kind="model"
    )
    message = await tools.observer.streams.open(attempt.id)
    observed = ObservedModelCall(
        attempt_id=attempt.id,
        message_id=message.id,
        output=AIMessage(content="", tool_calls=[call]),
    )
    observed.completed.set()
    await tools.journal.finish_attempt(attempt.id, "succeeded")
    tools.observer.calls[identifier] = observed
    tool = next(tool for tool in tools.tools if tool.name == name)
    request = ToolCallRequest(tool_call=call, tool=tool, state={}, runtime=None)

    async def handler(request):
        content = await tools.executor(name)(**request.tool_call["args"])
        return ToolMessage(content=content, tool_call_id=identifier)

    result = await tools.awrap_tool_call(request, handler)
    assert result.status == "success", result.content
    return json.loads(result.content)


async def test_workspace_absolute_read_still_uses_the_frozen_private_input(
    execution, tmp_path, monkeypatch
):
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        reader = tools[1]
        reader.read_view.owned_paths = ()
        target = reader.files.root / "file.txt"
        target.write_text("unaccepted sibling change", encoding="utf-8")
        result = await invoke(reader, "read_file", {"path": str(target)})
        assert result["path"] == "file.txt"
        assert result["text"] == "copy content"


@pytest.mark.parametrize("path_kind", ["outside", "traversal", "git_metadata"])
async def test_absolute_read_cannot_escape_the_private_snapshot_root(
    execution, tmp_path, monkeypatch, path_kind
):
    outside = tmp_path / "outside.txt"
    outside.write_text("outside must stay private", encoding="utf-8")
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        target = outside
        if path_kind == "traversal":
            target = tools[1].files.root / "unused" / ".." / "file.txt"
        elif path_kind == "git_metadata":
            target = tools[1].files.root / ".git" / "config"
        with pytest.raises(AssertionError, match="relative|outside"):
            await invoke(tools[1], "read_file", {"path": str(target)})
        assert outside.read_text(encoding="utf-8") == "outside must stay private"


async def test_paused_private_search_does_not_block_a_disjoint_workspace_write(
    execution, tmp_path, monkeypatch
):
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        write = asyncio.create_task(independent_write(tools[1]))
        try:
            done, _ = await asyncio.wait({write}, timeout=2)
            assert write in done, "Private search held the shared workspace lock."
            assert (await write)["path"] == "independent.txt"
            assert not search.done()
        finally:
            release.set()
            await asyncio.gather(write, return_exceptions=True)


async def test_independent_private_reads_overlap_but_same_view_refresh_waits(
    execution, tmp_path, monkeypatch
):
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        tools[0].files.target("file.txt").write_bytes(b"updated content")
        sibling = asyncio.create_task(invoke(tools[1], "read_file", {"path": "file.txt"}))
        same_view = asyncio.create_task(invoke(tools[0], "read_file", {"path": "file.txt"}))
        try:
            done, _ = await asyncio.wait({sibling}, timeout=2)
            assert sibling in done, "Independent private views shared one read lock."
            assert "copy content" in (await sibling)["text"]
            assert not same_view.done()
            assert tools[0].read_view.files.target("file.txt").read_bytes() == b"copy content"
            release.set()
            assert "copy content" in json.dumps(await search)
            assert "copy content" in (await same_view)["text"]
        finally:
            release.set()
            await asyncio.gather(sibling, same_view, return_exceptions=True)


async def test_validation_waits_for_private_read_without_holding_workspace_lock(
    execution, tmp_path, monkeypatch
):
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        tools[0].files.target("file.txt").write_bytes(b"validation candidate")
        capture = asyncio.create_task(candidate_snapshot(tools[0]))
        write = asyncio.create_task(independent_write(tools[1]))
        try:
            done, _ = await asyncio.wait({write}, timeout=2)
            assert write in done
            await write
            assert not capture.done(), "A snapshot refreshed a view still being read."
            release.set()
            await search
            snapshot = await asyncio.wait_for(capture, 3)
            entry = next(entry for entry in snapshot["manifest"].files if entry.path == "file.txt")
            assert snapshot["store"].blobs.read(entry.digest, entry.byte_length) == b"copy content"
        finally:
            release.set()
            await asyncio.gather(capture, write, return_exceptions=True)


async def test_cancelled_private_search_drains_its_worker_and_releases_view_lock(
    execution, tmp_path, monkeypatch
):
    async with private_tools(execution, tmp_path, monkeypatch) as (tools, search, release):
        search.cancel()
        outcome = await asyncio.wait_for(asyncio.gather(search, return_exceptions=True), 3)
        assert isinstance(outcome[0], asyncio.CancelledError)
        assert not release.is_set()
        result = await asyncio.wait_for(invoke(tools[0], "read_file", {"path": "file.txt"}), 3)
        assert result["text"] == "copy content"
