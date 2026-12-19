"""Opt-in release validation of every bundled native SDK, without provider credentials."""

import json
import os
from importlib.resources import files
from pathlib import Path

import pytest

from zeekagent.adapters.models.api.sdk_installation import SDKInstaller
from zeekagent.domain.installations import InstallationSettings


@pytest.mark.skipif(
    not os.environ.get("ZEEK_SDK_BUNDLE"), reason="Requires a prepared release SDK wheel bundle"
)
@pytest.mark.parametrize(
    "identifier",
    json.loads(
        files("zeekagent.resources").joinpath("providers/bundled-provider-sdks.json").read_text(encoding="utf-8")
    ),
)
async def test_release_sdk_installs_and_imports_offline_with_a_stable_reference(
    tmp_path, monkeypatch, identifier
):
    installer = SDKInstaller(tmp_path, bundle_dir=Path(os.environ["ZEEK_SDK_BUNDLE"]))

    async def reject_download(*args, **kwargs):
        raise AssertionError("Bundled SDK must not resolve or download from the network")

    monkeypatch.setattr(installer.resolver, "resolve", reject_download)
    plan = await installer.install(identifier, InstallationSettings())
    assert installer.environments.resolve(plan.reference, identifier).is_file()
    assert installer.inspect(identifier).reference == plan.reference
    assert (await installer.install(identifier, InstallationSettings())).reference == plan.reference
