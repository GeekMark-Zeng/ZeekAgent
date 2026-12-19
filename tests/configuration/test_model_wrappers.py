"""Wrapper configuration freezes leaf bindings and bounds their execution contract."""

import pytest

from tests.integration.test_kalibr_sdk import kalibr_binding
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.adapters.filesystem.internal.configuration.files import ConfigurationDocument
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderFileEntry


def document():
    parent = kalibr_binding("sdk_" + "a" * 64)
    return ConfigurationDocument(
        providers={
            "router": ProviderFileEntry(enabled=True, definition=parent.provider),
            "leaf": ProviderFileEntry(
                enabled=True, definition=parent.dependencies["selected-model"].provider
            ),
        }
    )


def resolve(value, tmp_path):
    return ModelResolver(None, AppSettings(data_dir=tmp_path)).resolve_documents(
        value,
        ConfigurationDocument(),
        workspace_id=None,
        turn_model="router/test-model",
        turn_model_present=True,
        session_model=None,
    )


def test_wrapper_freezes_leaf_configuration_independently_of_the_source_document(tmp_path):
    value = document()
    frozen = resolve(value, tmp_path)
    value.providers["leaf"].definition.base_url = "https://changed.test"
    child = frozen.dependencies["selected-model"]
    assert child.model_ref == "leaf/test-model" and child.provider_resource_id
    assert child.provider.base_url == "https://model.example.test/v1"
    assert not child.dependencies


@pytest.mark.parametrize("change", ["nested", "disabled", "tokens", "vision"])
def test_wrapper_rejects_unusable_or_incompatible_leaf_models(tmp_path, change):
    value = document()
    if change == "nested":
        value.providers["router"].definition.kalibr.paths = {"nested": "router/test-model"}
    elif change == "disabled":
        value.providers["leaf"].enabled = False
    elif change == "tokens":
        value.providers["router"].definition.model_profiles[0].max_output_tokens = 1024
    else:
        value.providers["leaf"].definition.model_profiles[0].vision = False
    with pytest.raises(ServiceError) as error:
        resolve(value, tmp_path)
    assert error.value.code in {
        ErrorCode.DEPENDENCY_CONFLICT,
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
    }
