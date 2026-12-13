"""Manual updates publish only complete environments and retain old checkpoint identities."""

import copy
from pathlib import Path

import pytest

from tests.integrations.test_sdk_resolution import report
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.files.api.package_installation import environment_python
from zeekagent.modules.capabilities.models.api.sdk_installation import SDKInstaller
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
    plan_from_report,
)


@pytest.mark.parametrize("fail_upgrade", [False, True])
async def test_manual_upgrade_retains_the_original_environment_and_configuration(
    tmp_path, monkeypatch, fail_upgrade
):
    installer = SDKInstaller(tmp_path)
    values = [report(), copy.deepcopy(report())]
    item = values[1]["install"][0]
    item["metadata"]["version"] = "1.2.0"
    item["download_info"]["url"] = item["download_info"]["url"].replace("1.1.0", "1.2.0")
    resolutions = []

    async def resolve(identifier, limits, **kwargs):
        resolutions.append(identifier)
        return plan_from_report(identifier, values[len(resolutions) - 1])

    async def install(plan, limits, **kwargs):
        if fail_upgrade and len(resolutions) > 1:
            raise ValueError("SDK import check failed")
        target = installer.environments.directory(plan.reference)
        executable = environment_python(target / "environment")
        executable.parent.mkdir(parents=True)
        executable.touch()
        (target / "manifest.json").write_text(plan.model_dump_json(), encoding="utf-8")
        return plan.reference

    monkeypatch.setattr(installer.resolver, "resolve", resolve)
    monkeypatch.setattr(installer.environments, "install", install)
    original = await installer.install("chatdeepseek", InstallationSettings())
    frozen = original.reference
    original_manifest = installer.environments.directory(frozen) / "manifest.json"
    original_bytes = original_manifest.read_bytes()
    reused = await installer.install("chatdeepseek", InstallationSettings())
    assert reused.reference == frozen and resolutions == ["chatdeepseek"]
    if fail_upgrade:
        with pytest.raises(ValueError, match="import check failed"):
            await installer.install("chatdeepseek", InstallationSettings(), upgrade=True)
        assert installer.inspect("chatdeepseek").reference == frozen
    else:
        updated = await installer.install("chatdeepseek", InstallationSettings(), upgrade=True)
        assert updated.reference != frozen
        assert installer.inspect("chatdeepseek").reference == updated.reference
    assert original_manifest.read_bytes() == original_bytes
    assert installer.environments.resolve(frozen, "chatdeepseek").is_file()
    assert resolutions == ["chatdeepseek", "chatdeepseek"]


def test_inspection_does_not_download_or_create_an_environment(tmp_path):
    assert SDKInstaller(tmp_path).inspect("chatopenai") is None
    assert not (tmp_path / "provider-runtimes").exists()


def test_empty_sdk_selection_behind_a_junction_is_denied(tmp_path, monkeypatch):
    installer = SDKInstaller(tmp_path)
    selection = tmp_path.resolve() / "provider-runtimes" / "selected"
    original = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda path: path == selection or original(path))
    with pytest.raises(ServiceError) as denied:
        installer.inspect("chatopenai")
    assert denied.value.code == ErrorCode.PERMISSION_DENIED
