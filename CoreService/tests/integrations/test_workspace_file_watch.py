"""Native file notifications include real edits and never expose linked contents."""

import asyncio
from contextlib import aclosing

import pytest
from watchfiles import Change

from tests.persistence.test_workspace_capture import init_git
from zeekagent.modules.capabilities.files.internal.integrations.workspace_file_watch import (
    WorkspaceFileWatch,
)


@pytest.mark.parametrize("action", ["edit", "add", "delete"])
async def test_native_watch_reports_file_changes_without_window_events(tmp_path, action):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before")
    stop = asyncio.Event()
    watch = WorkspaceFileWatch(root)
    async with aclosing(watch.batches(stop)) as stream:
        async with asyncio.timeout(5):
            assert await anext(stream) is False
            if action == "delete":
                await asyncio.to_thread(target.unlink)
            else:
                chosen = root / "new.txt" if action == "add" else target
                await asyncio.to_thread(chosen.write_text, "after")
            while not await anext(stream):
                pass
        stop.set()


def test_watch_filter_rejects_outside_paths_and_git_object_noise(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    git = root / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    watch = WorkspaceFileWatch(root)
    assert watch.accepts(Change.modified, str(git / "index"))
    assert not watch.accepts(Change.modified, str(git / "objects" / "noise"))
    assert not watch.accepts(Change.modified, str(tmp_path / "private.txt"))


async def test_native_watch_detects_git_initialization_after_observation_started(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    stop = asyncio.Event()
    watch = WorkspaceFileWatch(root)
    async with aclosing(watch.batches(stop)) as stream:
        async with asyncio.timeout(5):
            assert await anext(stream) is False
            await asyncio.to_thread(init_git, root)
            while not await anext(stream):
                pass
        stop.set()
