"""Inherited attachment references authorize only the fork that retains them."""

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_forks import finish_fork, fork, preview
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock


async def test_fork_can_page_inherited_text_but_cannot_read_unrelated_parent_artifacts(app, client):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    inherited = (
        await upload(
            client, data=b"Inherited complete text", media="text/plain", session_id=source["id"]
        )
    ).json()
    unrelated = (
        await upload(
            client,
            data=b"Unrelated parent output",
            media="text/plain",
            session_id=source["id"],
            key="unrelated",
        )
    ).json()
    async with app.state.connections.business.transaction() as transaction:
        message = await HistoryService(app.state.connections.business).record_message(
            transaction,
            source["id"],
            "user",
            [ContentBlock(type="artifact", artifact_id=inherited["id"])],
        )
    prepared = await preview(client, source["id"], message)
    child, _ = await fork(client, source["id"], prepared)
    child_id = (await finish_fork(app)).result.session_id
    result = await read_artifact(
        app.state.artifacts,
        child_id,
        {
            "artifact_id": inherited["id"],
            "offset": 10,
            "max_chars": 8,
        },
    )
    assert result["text"] == "complete" and result["next_offset"] == 18
    with pytest.raises(ServiceError) as rejected:
        await read_artifact(app.state.artifacts, child_id, {"artifact_id": unrelated["id"]})
    assert rejected.value.status_code == 403
