"""Current SDK resolution retains immutable plans and trusted artifact constraints."""

import copy

import pytest

from tests.integrations.test_sdk_resolution import ReportExecutor, report
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.provider_integrations import builtin_integrations
from zeekagent.modules.capabilities.models.api.sdk_resolution import SDKResolver
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
    plan_from_report,
)
from zeekagent.sdk_catalog import SDK_ADAPTERS


def test_every_available_builtin_has_an_installable_sdk_adapter():
    catalog = builtin_integrations()
    assert {item.id for item in catalog.items if item.implementation_status == "available"} <= set(
        SDK_ADAPTERS
    )


def test_current_resolution_accepts_new_versions_with_new_immutable_identity():
    first = plan_from_report("chatdeepseek", report())
    updated = copy.deepcopy(report())
    item = updated["install"][0]
    item["metadata"]["version"] = "1.2.0"
    item["download_info"]["url"] = item["download_info"]["url"].replace("1.1.0", "1.2.0")
    second = plan_from_report("chatdeepseek", updated)
    assert second.requirements.packages[0].version == "1.2.0"
    assert first.reference != second.reference


@pytest.mark.parametrize("invalid", ["host", "source", "missing-root", "prerelease"])
def test_current_resolution_rejects_untrusted_or_incomplete_artifacts(invalid):
    value = report()
    item = value["install"][0]
    if invalid == "host":
        item["download_info"]["url"] = item["download_info"]["url"].replace(
            "files.pythonhosted.org", "attacker.invalid"
        )
    elif invalid == "source":
        item["download_info"]["url"] = item["download_info"]["url"].replace(".whl", ".tar.gz")
    elif invalid == "prerelease":
        item["metadata"]["version"] = "2.0.0rc1"
        item["download_info"]["url"] = item["download_info"]["url"].replace("1.1.0", "2.0.0rc1")
    else:
        value["install"] = []
    with pytest.raises(ServiceError, match="complete, compatible"):
        plan_from_report("chatdeepseek", value)


async def test_current_resolution_does_not_pin_the_catalogs_old_sdk_version(tmp_path):
    executor = ReportExecutor()
    plan = await SDKResolver(tmp_path, executor=executor).resolve(
        "chatdeepseek", InstallationSettings()
    )
    argv = executor.calls[-1][0]
    assert "langchain-deepseek" in argv
    assert "langchain-deepseek==1.1.0" not in argv
    assert "--pre" not in argv
    assert plan.integration_id == "chatdeepseek"
    assert not executor.calls[-1][1].exists()


def test_current_resolution_retains_exact_audited_source_build_exceptions():
    from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
        reviewed_sources,
    )

    seed = reviewed_sources("chatwatsonx")
    assert seed is not None and seed.build_requirements is not None
    value = report()
    value["install"] = []
    for package in seed.requirements.packages:
        filename = package.name.replace("-", "_") + "-" + package.version
        filename += ".tar.gz" if package.name in seed.source_builds else "-py3-none-any.whl"
        value["install"].append(
            {
                "is_direct": False,
                "is_yanked": False,
                "metadata": {"name": package.name, "version": package.version},
                "download_info": {
                    "url": "https://files.pythonhosted.org/packages/" + filename,
                    "archive_info": {"hashes": {"sha256": package.sha256[0]}},
                },
            }
        )
    result = plan_from_report("chatwatsonx", value)
    assert result.source_builds == seed.source_builds
    assert result.build_requirements == seed.build_requirements
    item = next(item for item in value["install"] if item["metadata"]["name"] in seed.source_builds)
    old = item["metadata"]["version"]
    item["metadata"]["version"] = "999.0.0"
    item["download_info"]["url"] = item["download_info"]["url"].replace(old, "999.0.0")
    with pytest.raises(ServiceError):
        plan_from_report("chatwatsonx", value)


def test_cli_current_resolution_does_not_require_a_bundled_lock(tmp_path, monkeypatch, capsys):
    import json

    from zeekagent.provider_runtime_cli import main

    async def resolve(self, seed, limits, **kwargs):
        assert seed == "chatopenai"
        value = report()
        item = value["install"][0]
        item["metadata"]["name"] = "langchain-openai"
        item["download_info"]["url"] = item["download_info"]["url"].replace("deepseek", "openai")
        return plan_from_report(seed, value)

    monkeypatch.setattr(SDKResolver, "resolve", resolve)
    output = tmp_path / "current.json"
    main(
        ["resolve", "chatopenai", "--latest", "--output", str(output), "--data-dir", str(tmp_path)]
    )
    assert json.loads(output.read_text())["integration_id"] == "chatopenai"
    assert json.loads(capsys.readouterr().out)["action"] == "resolve"
