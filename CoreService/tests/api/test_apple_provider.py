"""Apple local configuration has explicit device and wire capability boundaries."""

import sys

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create
from tests.api.test_providers import provider_service as provider_service
from tests.integrations.test_models import binding
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


def apple_binding():
    selected = binding("openai_chat")
    value = selected.provider.model_dump(mode="json")
    value.update(
        integration_id="chatapplefoundationmodels",
        protocol="apple_foundation",
        base_url="local://apple-foundation-models",
        sdk_runtime_ref="sdk_" + "a" * 64,
    )
    value["model_profiles"][0]["name"] = "system"
    selected.provider = ProviderDefinition.model_validate(value)
    selected.profile = selected.provider.model_profiles[0]
    selected.model_ref = "test/system"
    return selected


async def test_apple_local_uri_roundtrips_without_network_credentials(provider_service):
    app, client = provider_service
    created = await create(client, definition=apple_binding().provider.model_dump(mode="json"))
    assert created.status_code == 201, created.text
    assert_design_schema("Provider", created.json())
    assert created.json()["definition"]["base_url"] == "local://apple-foundation-models"
    assert created.json()["definition"]["credential_ref"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"base_url": "https://unselected.test"},
        {"credential_ref": "key"},
        {"protocol": "openai_chat"},
    ],
)
def test_apple_cannot_silently_become_a_remote_provider(changes):
    value = apple_binding().provider.model_dump(mode="json")
    value.update(changes)
    with pytest.raises(ValidationError):
        ProviderDefinition.model_validate(value)


@pytest.mark.skipif(
    sys.platform == "darwin", reason="This case checks the unsupported host diagnostic."
)
async def test_apple_reports_the_required_platform_before_worker_launch(credentials, tmp_path):
    async def authorize(binding):
        pass

    async with ModelFactory(credentials, authorize, data_dir=tmp_path).open(
        apple_binding()
    ) as model:
        with pytest.raises(ServiceError, match="macOS 26") as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
