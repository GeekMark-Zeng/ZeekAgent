"""SDK upgrades retain complete frozen locks without permitting dependency mixtures."""

import json
from importlib.resources import files

import pytest
from pydantic import ValidationError

from zeekagent.adapters.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)
from zeekagent.resources.sdk_catalog import SDK_ADAPTERS

RECOVERY = json.loads(
    files("zeekagent.resources").joinpath("providers/sdk-recovery-versions.json").read_text()
)


@pytest.mark.parametrize("identifier", sorted(RECOVERY))
def test_a_frozen_reviewed_sdk_lock_remains_accepted_after_upgrading_defaults(identifier):
    packages = [
        {"name": name, "version": version, "sha256": ["a" * 64]}
        for name, version in RECOVERY[identifier].items()
    ]
    plan = SDKRuntimePlan(
        integration_id=identifier,
        system="win32",
        machine="AMD64",
        requirements={"packages": packages},
    )
    assert {item.name: item.version for item in plan.requirements.packages} == RECOVERY[identifier]


def test_mixing_a_current_dependency_into_a_frozen_sdk_lock_is_rejected():
    identifier = "chatwatsonx"
    root = SDK_ADAPTERS[identifier][0]
    packages = [
        {"name": name, "version": version, "sha256": ["a" * 64]}
        for name, version in RECOVERY[identifier].items()
    ]
    dependency = next(item for item in packages if item["name"] == "langchain-openai")
    dependency["version"] = "1.7.2"
    assert next(item for item in packages if item["name"] == root)["version"] == "1.1.0"
    with pytest.raises(ValidationError, match="reviewed dependencies"):
        SDKRuntimePlan(
            integration_id=identifier,
            system="win32",
            machine="AMD64",
            requirements={"packages": packages},
        )
