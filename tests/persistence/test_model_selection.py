"""Default-model precedence and bounded configuration loading follow explicit choices."""

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelPreference,
    ModelResolver,
)
from zeekagent.adapters.filesystem.internal.configuration.files import read_document
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.domain.resources import WorkspaceCreate


@pytest.mark.parametrize(
    "preference,expected,source",
    [
        (
            ModelPreference(
                "turn/model",
                True,
                "session/model",
                "agent/model",
                "workspace/model",
                "service/model",
            ),
            "turn/model",
            "turn",
        ),
        (
            ModelPreference(
                session_model="session/model",
                agent_model="agent/model",
                workspace_model="workspace/model",
                service_model="service/model",
            ),
            "session/model",
            "session",
        ),
        (
            ModelPreference(
                agent_model="agent/model",
                workspace_model="workspace/model",
                service_model="service/model",
            ),
            "agent/model",
            "agent",
        ),
        (
            ModelPreference(workspace_model="workspace/model", service_model="service/model"),
            "workspace/model",
            "workspace",
        ),
        (ModelPreference(service_model="service/model"), "service/model", "service"),
        (
            ModelPreference(
                turn_model_present=True, session_model="session/model", agent_model="agent/model"
            ),
            "agent/model",
            "agent",
        ),
    ],
)
def test_model_preference_uses_the_confirmed_priority(preference, expected, source):
    assert preference.select() == (expected, source)


def test_missing_model_does_not_guess_a_provider():
    with pytest.raises(ServiceError) as error:
        ModelPreference().select()
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert error.value.details["configuration_required"] == "model_ref"


@pytest.mark.parametrize(
    "content",
    [
        "settings: {}\nsettings: {}\n",
        "!!python/object/apply:os.system ['do-not-execute']",
        "settings: {cost: .nan}",
        "settings: &cycle {child: *cycle}",
        "unknown_root: true",
    ],
)
def test_unsafe_or_ambiguous_yaml_is_rejected_without_echoing_its_content(tmp_path, content):
    path = tmp_path / "config.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ServiceError) as error:
        read_document(path)
    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert "do-not-execute" not in error.value.message


def definition(base_url="https://models.example.test/v1"):
    return {
        "name": "shared",
        "protocol": "openai_chat",
        "base_url": base_url,
        "model_profiles": [
            {
                "name": "test/model",
                "context_window_tokens": 2176,
                "max_output_tokens": 128,
                "vision": False,
                "tool_calling": True,
                "structured_output": True,
            }
        ],
    }


@pytest.mark.parametrize(
    "url",
    [
        "file:///secret",
        "https://key:secret@example.test/v1",
        "https://example.test/v1?api_key=secret",
        "https://example.test/v1#secret",
    ],
)
def test_provider_endpoints_cannot_smuggle_credentials_or_non_http_protocols(url):
    with pytest.raises(ValidationError):
        ProviderDefinition.model_validate(definition(url))


def test_yaml_alias_expansion_is_rejected_before_materializing_repeated_content(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "settings:\n  one: &shared [value, value]\n  two: [*shared, *shared]\n", encoding="utf-8"
    )
    with pytest.raises(ServiceError) as error:
        read_document(path)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_repeated_configuration_reads_isolate_mutations_and_observe_same_size_file_edits(tmp_path):
    from zeekagent.adapters.filesystem.api.atomic_file import read_revision

    path = tmp_path / "config.yaml"
    original = {"providers": {"shared": {"enabled": True, "definition": definition()}}}
    path.write_text(json.dumps(original), encoding="utf-8")
    stamp = path.stat()
    first = read_revision(tmp_path, workspace=False)
    first.document.providers["shared"].definition.model_profiles.clear()
    repeated = read_document(path)
    assert [profile.name for profile in repeated.providers["shared"].definition.model_profiles] == [
        "test/model"
    ]
    repeated.providers.clear()
    assert read_document(path).providers["shared"].enabled

    revised = path.read_bytes().replace(b"test/model", b"next/model")
    path.write_bytes(revised)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    current = read_revision(tmp_path, workspace=False)
    assert current.digest != first.digest
    assert current.document.providers["shared"].definition.model_profiles[0].name == "next/model"
    path.write_bytes(b"settings: [")
    with pytest.raises(ServiceError) as error:
        read_document(path)
    assert error.value.code == ErrorCode.INVALID_REQUEST


async def test_workspace_provider_and_default_override_user_configuration(tmp_path: Path):
    data = tmp_path / "data"
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    settings = AppSettings(data_dir=data, default_model_ref="shared/test/model")
    connections = Connections(settings)
    await connections.open()
    assert connections.business is not None
    try:
        workspace = await ResourceService(connections.business).create_workspace(
            WorkspaceCreate(root_path=str(workspace_root)), "workspace"
        )
        (data / "config.yaml").write_text(
            json.dumps({"providers": {"shared": {"enabled": True, "definition": definition()}}}),
            encoding="utf-8",
        )
        (workspace_root / ".zeek").mkdir()
        (workspace_root / ".zeek" / "config.yaml").write_text(
            json.dumps(
                {
                    "settings": {"model_ref": "shared/test/model"},
                    "providers": {
                        "shared": {
                            "enabled": True,
                            "definition": definition("https://workspace.example.test/v1"),
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        resolver = ModelResolver(connections.business, settings)
        selected = await resolver.resolve(
            workspace_id=workspace.body["id"],
            turn_model=None,
            turn_model_present=False,
            session_model=None,
        )
        assert selected.selection_source == "workspace"
        assert selected.provider_scope == "workspace"
        assert selected.provider.base_url == "https://workspace.example.test/v1"
        assert selected.profile.name == "test/model"
        user = await resolver.resolve(
            workspace_id=None, turn_model=None, turn_model_present=False, session_model=None
        )
        assert user.selection_source == "service"
        assert user.provider.base_url == "https://models.example.test/v1"
    finally:
        await connections.close()


async def test_disabled_provider_is_not_selected_even_with_an_explicit_model(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    connections = Connections(settings)
    await connections.open()
    assert connections.business is not None
    try:
        (tmp_path / "config.yaml").write_text(
            json.dumps({"providers": {"shared": {"enabled": False, "definition": definition()}}}),
            encoding="utf-8",
        )
        with pytest.raises(ServiceError) as error:
            await ModelResolver(connections.business, settings).resolve(
                workspace_id=None,
                turn_model="shared/test/model",
                turn_model_present=True,
                session_model=None,
            )
        assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    finally:
        await connections.close()
