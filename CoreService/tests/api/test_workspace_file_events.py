"""File observation rechecks registered scope before publishing notifications."""

import asyncio
from contextlib import aclosing

import pytest
from sqlalchemy import update

from tests.api.test_change_views import app as app
from tests.api.test_change_views import client as client
from tests.api.test_change_views import register
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.files.internal.integrations.workspace_file_watch import (
    WorkspaceFileWatch,
)
from zeekagent.modules.service.internal.api.workspace_file_events import file_events
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces


async def test_file_notifications_stop_when_the_workspace_registration_is_removed(
    app, client, tmp_path
):
    root = tmp_path / "workspace"
    root.mkdir()
    identifier = await register(client, root)
    database = app.state.connections.business
    async with aclosing(file_events(database, identifier, WorkspaceFileWatch(root))) as stream:
        async with asyncio.timeout(5):
            initial = await anext(stream)
            assert b"workspace.watch_ready" in initial
            assert str(root).encode() not in initial
            async with database.transaction() as transaction:
                await transaction.connection.execute(
                    update(workspaces)
                    .where(workspaces.c.id == identifier)
                    .values(deleted_at=utc_now().isoformat())
                )
            await asyncio.to_thread((root / "new.txt").write_text, "after revocation")
            with pytest.raises(ServiceError) as stopped:
                await anext(stream)
            assert stopped.value.status_code == 404
