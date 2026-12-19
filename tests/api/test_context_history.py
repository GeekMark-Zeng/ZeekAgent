"""Context history uses revision polling without duplicating stored model input."""

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import wait_status
from tests.api.test_session_starts import body
from tests.api.test_session_starts import start_service as start_service
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.runs import Usage


async def test_context_history_pages_and_returns_later_updates(start_service):
    app, client, *_ = start_service
    started = (
        await client.post(
            "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "trace-context"}
        )
    ).json()
    await wait_status(client, started["run"]["run_id"], {"succeeded"})
    path = f"/api/v1/sessions/{started['session']['id']}/contexts"
    page = await client.get(path, params={"limit": 1})
    assert page.status_code == 200, page.text
    assert_design_schema("ContextHistoryPage", page.json())
    first = page.json()["items"][0]
    assert first["kind"] == "observed" and first["invocation_id"]
    cursor = page.json()["next_version"]
    while page.json()["has_more"]:
        page = await client.get(path, params={"after_version": cursor, "limit": 1})
        assert all(item["version"] > cursor for item in page.json()["items"])
        cursor = page.json()["next_version"]
    assert (await client.get(path, params={"after_version": cursor})).json()["items"] == []
    await ContextService(app.state.connections.business).usage(
        first["attempt_id"], Usage(input_tokens=17)
    )
    update = (await client.get(path, params={"after_version": cursor})).json()
    assert [item["id"] for item in update["items"]] == [first["id"]]
    assert update["items"][0]["usage"]["input_tokens"] == 17
    assert update["next_version"] > cursor
    assert (await client.get("/api/v1/sessions/missing/contexts")).status_code == 404
