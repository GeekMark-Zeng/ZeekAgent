"""Effort settings round-trip through configuration and are frozen with accepted runs."""

import json

import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create, definition, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.storage.internal.application.contexts import ContextService


async def test_model_effort_round_trips_through_provider_and_model_apis(provider_service):
    app, client = provider_service
    value = definition()
    value["model_profiles"][0].update(
        reasoning=True, reasoning_effort="high", reasoning_effort_levels=["low", "high"]
    )
    response = await create(client, definition=value)
    assert response.status_code == 201, response.text
    assert_design_schema("Provider", response.json())
    location = response.headers["Location"]
    assert (await client.get(location)).json()["definition"] == value
    models = (await client.get(location + "/models")).json()
    assert models["items"] == value["model_profiles"]
    assert_design_schema("ModelPage", models)
    saved = yaml.safe_load((app.state.settings.data_dir / "config.yaml").read_text())
    assert saved["providers"]["test"]["definition"] == value
    assert (await resolve(app)).profile.reasoning_effort == "high"


@pytest.mark.parametrize("effort", [None, "custom-level"])
async def test_unlisted_model_effort_is_explicit_or_uses_provider_default(provider_service, effort):
    _, client = provider_service
    value = definition()
    value["model_profiles"][0].update(reasoning=True, reasoning_effort=effort)
    response = await create(client, definition=value)
    assert response.status_code == 201, response.text
    stored = response.json()["definition"]["model_profiles"][0]
    assert stored.get("reasoning_effort") == effort
    assert "reasoning_effort_levels" not in stored
    if effort is None:
        assert "reasoning_effort" not in stored


async def test_accepted_effort_and_observed_context_do_not_adopt_later_configuration(execution):
    runs, driver, session, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(reasoning=True, reasoning_effort="high", reasoning_effort_levels=["low", "high"])
    path.write_text(json.dumps(document), encoding="utf-8")
    first = await accept(runs, session, "first")
    profile["reasoning_effort"] = "low"
    path.write_text(json.dumps(document), encoding="utf-8")
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.id)).status == "succeeded"
    assert requests[0]["reasoning_effort"] == "high"
    assert (await runs.configuration(first.id)).model_binding.profile.reasoning_effort == "high"
    context = await ContextService(runs.database).get(session_id=session)
    assert context.reasoning_effort == "high"
    assert_design_schema("Context", context.model_dump(mode="json"))
    second = await accept(runs, session, "second")
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(second.id)).status == "succeeded"
    assert requests[-1]["reasoning_effort"] == "low"
    assert (await ContextService(runs.database).get(session_id=session)).reasoning_effort == "low"
