"""Bundled SDKs install offline; upgrades retain the existing explicit resolver path."""

import asyncio
import json
from importlib.resources import files
from unittest.mock import AsyncMock

import pytest

from tests.integrations.test_installer_extra_markers import wheel_index
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.files.api.package_installation import (
    environment_python,
    prepare_dependency_environment,
)
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKRuntimePlan
from zeekagent.modules.capabilities.models.api.sdk_installation import SDKInstaller
from zeekagent.modules.capabilities.models.internal.integrations.sdk_bundle import bundled_plan


def fixture_bundle(tmp_path):
    plan = SDKRuntimePlan.model_validate_json(
        files("zeekagent")
        .joinpath("data/sdk-runtime-locks/chatdeepseek-win32-amd64.json")
        .read_bytes()
    )
    root = tmp_path / "bundle"
    (root / "wheels").mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "plans": {plan.integration_id: plan.reference}})
    )
    return root, plan


@pytest.mark.parametrize("same_lock", [True, False])
async def test_explicit_install_restores_a_missing_selection_only_from_its_exact_bundle(
    tmp_path, monkeypatch, same_lock
):
    bundle, plan = fixture_bundle(tmp_path)
    installer = SDKInstaller(tmp_path / "fresh-profile", bundle_dir=bundle)
    frozen = plan.reference if same_lock else "sdk_" + "1" * 64
    selected = installer.environments.root / "selected" / f"{plan.integration_id}.json"
    selected.parent.mkdir(parents=True)
    original = json.dumps({"sdk_runtime_ref": frozen}).encode()
    selected.write_bytes(original)
    download = AsyncMock(side_effect=AssertionError("Restoring a frozen SDK must stay offline"))
    install = AsyncMock(return_value=plan.reference)
    monkeypatch.setattr(installer.resolver, "resolve", download)
    monkeypatch.setattr(installer.environments, "install", install)
    if same_lock:
        result = await installer.install(plan.integration_id, InstallationSettings())
        assert result.reference == frozen
        install.assert_awaited_once_with(plan, InstallationSettings(), wheelhouse=bundle / "wheels")
    else:
        with pytest.raises(ServiceError):
            await installer.install(plan.integration_id, InstallationSettings())
        install.assert_not_awaited()
    download.assert_not_awaited()
    assert selected.read_bytes() == original


async def test_explicit_upgrade_can_replace_a_missing_nonbundled_lock(tmp_path, monkeypatch):
    bundle, plan = fixture_bundle(tmp_path)
    installer = SDKInstaller(tmp_path / "fresh-profile", bundle_dir=bundle)
    selected = installer.environments.root / "selected" / f"{plan.integration_id}.json"
    selected.parent.mkdir(parents=True)
    selected.write_text(json.dumps({"sdk_runtime_ref": "sdk_" + "1" * 64}))
    resolve = AsyncMock(return_value=plan)
    install = AsyncMock(return_value=plan.reference)
    monkeypatch.setattr(installer.resolver, "resolve", resolve)
    monkeypatch.setattr(installer.environments, "install", install)
    limits = InstallationSettings()
    result = await installer.install(plan.integration_id, limits, upgrade=True)
    assert result.reference == plan.reference
    resolve.assert_awaited_once_with(plan.integration_id, limits, proxy=None)
    install.assert_awaited_once_with(plan, limits, proxy=None)
    assert json.loads(selected.read_bytes())["sdk_runtime_ref"] == result.reference


async def test_first_install_uses_the_offline_bundle_but_manual_upgrade_resolves_again(
    tmp_path, monkeypatch
):
    root, plan = fixture_bundle(tmp_path)
    installer = SDKInstaller(tmp_path / "data", bundle_dir=root)
    sources = []
    resolutions = []

    async def resolve(identifier, limits, **kwargs):
        resolutions.append(identifier)
        return plan

    async def install(selected, limits, **kwargs):
        sources.append(kwargs.get("wheelhouse"))
        assert selected.reference == plan.reference
        return plan.reference

    monkeypatch.setattr(installer.resolver, "resolve", resolve)
    monkeypatch.setattr(installer.environments, "install", install)
    monkeypatch.setattr(installer, "inspect", lambda identifier: None)
    installer.environments.root.mkdir(parents=True)
    await installer.install("chatdeepseek", InstallationSettings())
    assert sources == [root / "wheels"] and resolutions == []
    await installer.install("chatdeepseek", InstallationSettings(), upgrade=True)
    assert sources == [root / "wheels", None]
    assert resolutions == ["chatdeepseek"]


@pytest.mark.parametrize("invalid", ["identity", "schema", "missing-wheels", "unexpected-file"])
def test_incomplete_or_replaced_bundle_does_not_silently_download(tmp_path, invalid):
    root, plan = fixture_bundle(tmp_path)
    if invalid == "missing-wheels":
        (root / "wheels").rmdir()
    elif invalid == "unexpected-file":
        (root / "wheels" / "setup.py").write_text("raise RuntimeError()")
    else:
        (root / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": 2 if invalid == "schema" else 1,
                    "plans": {
                        "chatdeepseek": "sdk_" + "0" * 64
                        if invalid == "identity"
                        else plan.reference
                    },
                }
            )
        )
    with pytest.raises(ServiceError, match="bundle|bundled"):
        bundled_plan("chatdeepseek", root)


def test_non_bundled_provider_and_external_service_keep_on_demand_installation(tmp_path):
    root, _ = fixture_bundle(tmp_path)
    assert bundled_plan("chatopenai", tmp_path / "absent") is None
    assert bundled_plan("chatwatsonx", root) is None


def test_desktop_missing_the_entire_bundle_does_not_silently_download(tmp_path):
    (tmp_path / "studio-runtime.json").write_text("{}")
    with pytest.raises(ServiceError, match="bundle|bundled"):
        bundled_plan("chatopenai", tmp_path / "provider-sdk-bundle")


@pytest.mark.parametrize("corrupt", [False, True])
async def test_offline_install_needs_no_index_and_rejects_changed_wheel_bytes(tmp_path, corrupt):
    root = tmp_path / "index"
    with wheel_index(root) as requirements:
        pass
    # The original index is stopped. Only the immutable local wheel may be used.
    if corrupt:
        next((root / "artifacts").glob("*.whl")).write_bytes(b"changed package")

    async def install():
        await prepare_dependency_environment(
            tmp_path / "environment",
            requirements,
            InstallationSettings(install_timeout_seconds=30),
            wheelhouse=root / "artifacts",
        )

    if corrupt:
        with pytest.raises(ServiceError):
            await install()
        return
    await install()
    process = await asyncio.create_subprocess_exec(
        str(environment_python(tmp_path / "environment")),
        "-I",
        "-c",
        "import zeek_marker_probe; print(zeek_marker_probe.VALUE)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), 15)
    assert process.returncode == 0, stderr.decode()
    assert stdout.strip() == b"installed"
