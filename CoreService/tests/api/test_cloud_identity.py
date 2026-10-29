"""Cloud identity configuration is explicit, frozen, and independent of client access."""

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create
from tests.api.test_providers import provider_service as provider_service
from tests.integrations.test_common_sdk_models import selected_sdk
from zeekagent.domain.cloud_identity import CloudIdentityOptions
from zeekagent.domain.oci import OCIOptions
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest


@pytest.mark.parametrize(
    "identifier,options,credential",
    [
        (
            "azureaichatcompletionsmodel",
            {"mode": "azure_client_secret", "tenant_id": "tenant", "client_id": "client"},
            "credential-reference",
        ),
        ("chatvertexai", {"mode": "google_adc"}, None),
        ("chatbedrock", {"mode": "aws_profile", "profile": "selected"}, None),
        (
            "chatdatabricks",
            {"mode": "databricks_oauth", "client_id": "client"},
            "credential-reference",
        ),
    ],
)
async def test_cloud_identity_roundtrips_and_changes_the_activation_fingerprint(
    provider_service, identifier, options, credential
):
    app, client = provider_service
    original = selected_sdk(identifier, "sdk_" + "a" * 64, credential).provider
    value = original.model_dump(mode="json")
    value["cloud_identity"] = options
    expected = ProviderDefinition.model_validate(value)
    assert activation_digest(expected, "workspace") != activation_digest(original, "workspace")
    response = await create(client, definition=value)
    assert response.status_code == 201, response.text
    assert_design_schema("Provider", response.json())
    assert response.json()["definition"]["cloud_identity"] == options


@pytest.mark.parametrize(
    "options",
    [
        {"mode": "azure_cli"},
        {"mode": "azure_client_secret", "tenant_id": "tenant"},
        {"mode": "google_adc", "client_id": "unused"},
        {"mode": "aws_profile", "config_path": "relative/config"},
        {"mode": "databricks_oauth", "client_id": "client", "profile": "unused"},
    ],
)
def test_cloud_identity_rejects_incomplete_or_unused_options(options):
    with pytest.raises(ValidationError):
        CloudIdentityOptions.model_validate(options)


def test_cloud_identity_cannot_send_a_google_identity_to_an_unrelated_provider():
    value = selected_sdk("chatbedrock", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value["cloud_identity"] = {"mode": "google_adc"}
    with pytest.raises(ValidationError, match="does not match"):
        ProviderDefinition.model_validate(value)


def test_secret_identity_requires_a_credential_reference():
    value = selected_sdk("chatbedrock", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value["cloud_identity"] = {"mode": "aws_keys"}
    with pytest.raises(ValidationError, match="credential reference"):
        ProviderDefinition.model_validate(value)


def test_oci_profile_cannot_change_target_with_the_service_working_directory():
    with pytest.raises(ValidationError, match="absolute"):
        OCIOptions(compartment_id="test", auth_mode="profile", config_file="relative/config")
