"""OCI protocol configuration and explicit catalog boundaries are public contracts."""

import httpx
import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create
from tests.integrations.test_common_sdk_models import selected_sdk
from zeekagent.config import AppSettings
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def provider_service(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            yield app, client


@pytest.mark.parametrize("identifier", ["chatocigenerativeai", "chatocimodeldeployment"])
async def test_oci_config_roundtrips_and_does_not_guess_a_catalog(provider_service, identifier):
    app, client = provider_service
    definition = selected_sdk(identifier, "sdk_" + "a" * 64).provider.model_dump(mode="json")
    created = await create(client, key="oci", definition=definition)
    assert created.status_code == 201, created.text
    assert_design_schema("Provider", created.json())
    assert created.json()["definition"] == definition
    result = await client.post(
        f"/api/v1/providers/{created.json()['id']}/models/discover",
        headers={"Idempotency-Key": "discover"},
        json={},
    )
    assert (
        result.status_code == 422
        and result.json()["error"]["code"] == "model_capability_unsupported"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("compartment_id", "ocid1.compartment.other"),
        ("dialect", "cohere"),
        ("auth_mode", "security_token"),
    ],
)
def test_oci_identity_or_dialect_change_invalidates_activation(field, value):
    definition = selected_sdk("chatocigenerativeai", "sdk_" + "a" * 64).provider
    before = activation_digest(definition, "workspace")
    setattr(definition.oci, field, value)
    assert activation_digest(definition, "workspace") != before


@pytest.mark.parametrize(
    "changes",
    [
        {"oci": None},
        {"protocol": "openai_chat"},
        {"oci": {"compartment_id": "test", "auth_mode": "profile"}},
    ],
)
def test_oci_incomplete_or_mismatched_configuration_is_rejected(changes):
    value = selected_sdk("chatocigenerativeai", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value.update(changes)
    with pytest.raises(ValidationError):
        ProviderDefinition.model_validate(value)
