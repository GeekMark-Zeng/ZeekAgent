"""Watsonx public configuration, discovery, and target changes retain their contract."""

import httpx
import httpx2
import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import wait_job
from tests.api.test_providers import create
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_sdk_models import isolate_sdk_storage
from zeekagent.config import AppSettings
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest
from zeekagent.modules.service.bootstrap import create_app


@pytest.mark.parametrize("common_sdk", ["chatwatsonx"], indirect=True)
@pytest.mark.parametrize("mode", ["foundation", "deployment"])
async def test_watsonx_discovery_lists_only_foundation_models(
    common_sdk, tmp_path, monkeypatch, mode
):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        assert request.url.path == "/ml/v1/foundation_model_specs"
        assert request.method == "GET" and request.url.params["version"] == "2024-10-08"
        return httpx2.Response(
            200, json={"resources": [{"model_id": "ibm/test", "label": "Test"}], "next": None}
        )

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            selected = selected_sdk(identifier, runtime)
            selected.provider.watsonx.mode = mode
            created = await create(
                client, key="watsonx", definition=selected.provider.model_dump(mode="json")
            )
            assert created.status_code == 201, created.text
            assert_design_schema("Provider", created.json())
            accepted = await client.post(
                f"/api/v1/providers/{created.json()['id']}/models/discover",
                headers={"Idempotency-Key": "discover"},
                json={},
            )
            if mode == "deployment":
                assert accepted.status_code == 422 and not sent
            else:
                assert accepted.status_code == 202, accepted.text
                job = await wait_job(client, accepted.json()["job_id"])
                assert job["status"] == "succeeded", job
                model = job["result"]["models"][0]
                assert model["name"] == "ibm/test" and model["display_name"] == "Test"
                assert model["vision"] is None and model["tool_calling"] is None
                assert len(sent) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("api_version", "2026-01-01"),
        ("project_id", "other-project"),
        ("mode", "deployment"),
        ("auth_mode", "iam_api_key"),
        ("iam_url", "https://identity.example.test/token"),
    ],
)
def test_watsonx_target_changes_require_new_activation(field, value):
    definition = selected_sdk("chatwatsonx", "sdk_" + "a" * 64).provider
    before = activation_digest(definition, "workspace")
    setattr(definition.watsonx, field, value)
    assert activation_digest(definition, "workspace") != before


@pytest.mark.parametrize(
    "options",
    [
        {"api_version": "2024-02-30", "project_id": "project"},
        {"api_version": "2024-10-08"},
        {"api_version": "2024-10-08", "project_id": "project", "space_id": "space"},
    ],
)
def test_watsonx_invalid_scope_is_rejected(options):
    definition = selected_sdk("chatwatsonx", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    definition["watsonx"] = options
    with pytest.raises(ValidationError):
        ProviderDefinition.model_validate(definition)
