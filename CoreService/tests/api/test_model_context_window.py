"""Model window configuration reserves output without reinterpreting legacy profiles."""

import pytest
import yaml

from tests.api.test_providers import create, definition, resolve
from tests.api.test_providers import provider_service as provider_service
from zeekagent.domain.providers import ModelProfile


def window_definition(window=8192, output=1024):
    value = definition()
    profile = value["model_profiles"][0]
    del profile["max_input_tokens"]
    profile.update(context_window_tokens=window, max_output_tokens=output)
    return value


async def test_context_window_round_trips_without_a_manual_input_budget(provider_service):
    app, client = provider_service
    value = window_definition()
    response = await create(client, definition=value)
    assert response.status_code == 201, response.text
    assert response.json()["definition"] == value
    selected = await resolve(app)
    assert selected.profile.input_token_limit == 7168
    stored = yaml.safe_load((app.state.settings.data_dir / "config.yaml").read_text())
    assert stored["providers"]["test"]["definition"] == value
    assert (await client.get(response.headers["Location"])).json() == response.json()
    assert (await create(client, definition=value)).json() == response.json()


@pytest.mark.parametrize("invalid", ["both", "neither", "null", "equal", "exceeds", "boolean"])
async def test_model_window_rejects_ambiguous_or_exhausted_capacity(provider_service, invalid):
    _, client = provider_service
    value = window_definition()
    profile = value["model_profiles"][0]
    if invalid == "both":
        profile["max_input_tokens"] = 2048
    elif invalid == "neither":
        del profile["context_window_tokens"]
    elif invalid == "null":
        profile["context_window_tokens"] = None
    elif invalid in {"equal", "exceeds"}:
        profile["max_output_tokens"] = 8192 + (invalid == "exceeds")
    else:
        profile["context_window_tokens"] = True
    rejected = await create(client, definition=value)
    assert rejected.status_code == 422, rejected.text


def test_legacy_profile_preserves_input_capacity_and_exact_serialized_identity():
    value = definition()["model_profiles"][0]
    profile = ModelProfile.model_validate(value)
    assert profile.input_token_limit == value["max_input_tokens"]
    assert profile.context_window_tokens is None
    assert profile.model_dump(mode="json") == value


@pytest.mark.parametrize("legacy", [True, False])
def test_lowering_internal_output_limit_preserves_valid_capacity_semantics(legacy):
    value = (definition() if legacy else window_definition())["model_profiles"][0]
    if legacy:
        value["max_input_tokens"] = 2048
    profile = ModelProfile.model_validate(value)
    profile.max_output_tokens = 64
    assert profile.input_token_limit == (2048 if legacy else 8128)
    assert ModelProfile.model_validate(profile.model_dump()) == profile
