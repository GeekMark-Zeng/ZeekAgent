"""SDK runtime identities reject incomplete, altered, or cross-platform installations."""

import json
import platform
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.integrations.test_models import binding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.files.internal.integrations.package_installation import (
    environment_python,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
    worker_environment,
)


def runtime_plan():
    return SDKRuntimePlan(
        integration_id="chatdeepseek",
        system=sys.platform,
        machine=platform.machine(),
        requirements={
            "packages": [{"name": "langchain-deepseek", "version": "1.1.0", "sha256": ["a" * 64]}]
        },
    )


def test_worker_environment_removes_ambient_credentials_and_replaces_user_config_roots(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "must-not-inherit")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    environment = worker_environment(tmp_path)
    assert not {"DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ALL_PROXY"}.intersection(environment)
    assert environment["HOME"] == environment["USERPROFILE"] == str(tmp_path)
    assert environment["APPDATA"] == environment["LOCALAPPDATA"] == str(tmp_path)
    assert environment["LANGSMITH_TRACING"] == "false"


@pytest.mark.parametrize("invalid", ["missing-root", "duplicate", "missing-hash"])
def test_runtime_plan_requires_root_and_complete_hash_declarations(invalid):
    value = runtime_plan().model_dump(mode="json")
    packages = value["requirements"]["packages"]
    if invalid == "missing-root":
        packages[0]["name"] = "unrelated-package"
    elif invalid == "duplicate":
        packages.append({**packages[0], "name": "langchain_deepseek"})
    else:
        packages[0]["sha256"] = []
    with pytest.raises(ValidationError):
        SDKRuntimePlan.model_validate(value)


def test_nvidia_plan_rejects_an_unaudited_version_before_installation():
    value = runtime_plan().model_dump(mode="json")
    value["integration_id"] = "chatnvidia"
    root = value["requirements"]["packages"][0]
    root.update(name="langchain-nvidia-ai-endpoints", version="1.4.4")
    with pytest.raises(ValidationError, match="requires SDK version"):
        SDKRuntimePlan.model_validate(value)


def test_new_sdk_directory_limits_path_length_without_shortening_runtime_identity(tmp_path):
    plan = runtime_plan()
    location = SDKEnvironments(tmp_path).directory(plan.reference)
    assert len(location.name) <= 24
    assert len(plan.reference) == 68


def test_existing_frozen_sdk_directory_is_kept_when_its_manifest_exists(tmp_path):
    plan = runtime_plan()
    old = tmp_path / "provider-runtimes" / plan.reference
    old.mkdir(parents=True)
    (old / "manifest.json").write_text(plan.model_dump_json(), encoding="utf-8")
    assert SDKEnvironments(tmp_path).directory(plan.reference) == old


def test_incomplete_runtime_is_not_executable_and_cannot_escape_storage(tmp_path):
    storage = SDKEnvironments(tmp_path)
    plan = runtime_plan()
    path = storage.directory(plan.reference)
    path.mkdir(parents=True)
    with pytest.raises(ServiceError) as unavailable:
        storage.resolve(plan.reference, "chatdeepseek")
    assert unavailable.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    with pytest.raises(ServiceError) as escaped:
        storage.directory("../../python")
    assert escaped.value.code == ErrorCode.INVALID_REQUEST


@pytest.mark.parametrize("change", ["lock", "integration", "platform"])
def test_runtime_manifest_cannot_redirect_its_frozen_reference(tmp_path, change):
    storage = SDKEnvironments(tmp_path)
    plan = runtime_plan()
    path = storage.directory(plan.reference)
    executable = environment_python(path / "environment")
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    data = plan.model_dump(mode="json")
    if change == "lock":
        data["requirements"]["packages"][0]["version"] = "9.9.9"
    elif change == "platform":
        data["machine"] = "incompatible-machine"
    (path / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ServiceError) as mismatch:
        storage.resolve(
            plan.reference, "chatanthropic" if change == "integration" else "chatdeepseek"
        )
    assert mismatch.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


@pytest.mark.parametrize("case", ["required", "wrong-integration", "path"])
def test_sdk_provider_requires_a_reference_without_accepting_interpreter_paths(case):
    value = binding("openai_chat").provider.model_dump(mode="json")
    value.update(integration_id="chatdeepseek", sdk_runtime_ref=runtime_plan().reference)
    if case == "required":
        del value["sdk_runtime_ref"]
    elif case == "wrong-integration":
        value["integration_id"] = "unregistered-provider"
    else:
        value["sdk_runtime_ref"] = str(Path(sys.executable))
    with pytest.raises(ValidationError):
        ProviderDefinition.model_validate(value)
