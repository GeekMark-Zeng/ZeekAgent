"""History query views preserve exact scope and immutable artifact identities."""

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_history import ContextHistoryQueries
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.resources import SessionCreate


async def test_history_query_view_does_not_include_another_sessions_sources(execution):
    runs, _, session, *_ = execution
    await accept(runs, session, "first-session")
    sibling = await ResourceService(runs.database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), "sibling"
    )
    await accept(runs, sibling.body["id"], "second-session")
    reader = ContextHistoryQueries(runs.database)

    first = await reader.records(session, 0)
    second = await reader.records(sibling.body["id"], 0)

    assert first and second
    assert first.keys().isdisjoint(second)
    assert await reader.records(session, 1) == {}


async def test_artifact_metadata_query_returns_only_requested_immutable_records(execution):
    runs, driver, session, *_ = execution
    artifacts = ArtifactService(runs.database, driver.settings)
    metadata = ArtifactUploadMetadata(session_id=session)
    first = await artifacts.upload(b"first", "text/plain", metadata, "first")
    second = await artifacts.upload(b"second", "text/plain", metadata, "second")

    selected = await artifacts.metadata_many({first.body["id"], "missing"})

    assert set(selected) == {first.body["id"]}
    assert selected[first.body["id"]] == await artifacts.get(first.body["id"])
    assert second.body["id"] not in selected
