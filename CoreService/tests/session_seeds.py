"""Seed preexisting sessions for tests unrelated to first-message admission.

This helper uses internal persistence and an explicit DeepBuild selection;
it does not create a public HTTP endpoint. Pass mode=None to inherit the configured mode.
The public creation contract is exercised in test_session_starts.py.
"""

import httpx
from fastapi.testclient import TestClient

from zeekagent.application.resources import ResourceService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import SessionCreate


async def _seed(app, payload, headers):
    payload = {"mode": "deepbuild", "permission_level": "full", **payload}
    service = ResourceService(
        app.state.connections.business,
        app.state.working_copies.allocate,
        verify_agent=app.state.agents.validate_main,
    )
    try:
        result = await service.create_session(
            SessionCreate.model_validate(payload), headers["Idempotency-Key"]
        )
    except ServiceError as error:
        return httpx.Response(
            error.status_code, json=error.response("fixture").model_dump(mode="json")
        )
    return httpx.Response(result.status_code, json=result.body, headers=result.headers)


def seed_session(client, *, json, headers):
    if isinstance(client, TestClient):
        return client.portal.call(_seed, client.app, json, headers)
    assert isinstance(client._transport, httpx.ASGITransport)
    return _seed(client._transport.app, json, headers)
