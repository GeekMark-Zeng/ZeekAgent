"""Public resolver plans retain audited versions and reject untrusted or incomplete reports."""

import asyncio
import copy
import json
import platform
import sys
from pathlib import Path

import pytest

from tests.integrations.test_sdk_environments import runtime_plan
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
    SDKResolver,
    plan_from_report,
)
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
    ProcessResult,
)
from zeekagent.provider_runtime_cli import main


def report():
    return {
        "version": "1",
        "environment": {
            "sys_platform": sys.platform,
            "platform_machine": platform.machine(),
            "python_version": "3.12",
            "implementation_name": "cpython",
        },
        "install": [
            {
                "is_direct": False,
                "is_yanked": False,
                "metadata": {"name": "langchain-deepseek", "version": "1.1.0"},
                "download_info": {
                    "url": "https://files.pythonhosted.org/packages/langchain_deepseek-1.1.0-py3-none-any.whl",
                    "archive_info": {"hashes": {"sha256": "a" * 64}},
                },
            }
        ],
    }


def test_report_lock_is_deterministic_and_targets_the_actual_host():
    value = report()
    dependency = copy.deepcopy(value["install"][0])
    dependency["metadata"] = {"name": "httpx", "version": "0.28.1"}
    dependency["download_info"]["url"] = (
        "https://files.pythonhosted.org/packages/httpx-0.28.1-py3-none-any.whl"
    )
    value["install"].append(dependency)
    seed = runtime_plan().model_copy(update={"system": "darwin", "machine": "arm64"})
    result = plan_from_report(seed, value)
    value["install"].reverse()
    assert plan_from_report(seed, value).reference == result.reference
    assert result.system == sys.platform and result.machine == platform.machine()
    assert [p.name for p in result.requirements.packages] == ["httpx", "langchain-deepseek"]
    assert result.requirements.packages[1].sha256 == ["a" * 64]


@pytest.mark.parametrize(
    "invalid",
    [
        "report-version",
        "host",
        "python",
        "hash",
        "source",
        "hosted-url",
        "credentials",
        "filename",
        "version",
        "missing-root",
        "duplicate",
        "direct",
        "yanked",
        "malformed",
    ],
)
def test_invalid_reports_do_not_produce_installable_plans(invalid):
    value = report()
    item = value["install"][0]
    if invalid == "report-version":
        value["version"] = "2"
    elif invalid == "host":
        value["environment"]["platform_machine"] = "wrong"
    elif invalid == "python":
        value["environment"]["python_version"] = "3.13"
    elif invalid == "hash":
        item["download_info"]["archive_info"]["hashes"].clear()
    elif invalid == "source":
        item["download_info"]["url"] = item["download_info"]["url"].replace(".whl", ".tar.gz")
    elif invalid == "hosted-url":
        item["download_info"]["url"] = item["download_info"]["url"].replace(
            "files.pythonhosted.org", "attacker.invalid"
        )
    elif invalid == "credentials":
        item["download_info"]["url"] = item["download_info"]["url"].replace(
            "https://", "https://secret@"
        )
    elif invalid == "filename":
        item["download_info"]["url"] = item["download_info"]["url"].replace("deepseek", "other")
    elif invalid == "version":
        item["metadata"]["version"] = "9.0.0"
    elif invalid == "missing-root":
        value["install"] = []
    elif invalid == "duplicate":
        value["install"].append(item)
    elif invalid == "direct":
        item["is_direct"] = True
    elif invalid == "yanked":
        item["is_yanked"] = True
    else:
        value = []
    with pytest.raises(ServiceError, match="complete, compatible"):
        plan_from_report(runtime_plan(), value)


class ReportExecutor(NativeExecutor):
    def __init__(self, fail=False, cancel=False):
        self.calls = []
        self.fail = fail
        self.cancel = cancel

    async def run(self, argv, cwd, sink, **kwargs):
        self.calls.append((argv, cwd, kwargs))
        if self.cancel:
            raise asyncio.CancelledError
        if self.fail:
            return ProcessResult(1, "completed", b"", b"failed")
        if "--report" in argv:
            await asyncio.to_thread(
                Path(argv[argv.index("--report") + 1]).write_text,
                json.dumps(report()),
                encoding="utf-8",
            )
        return ProcessResult(0, "completed", b"", b"")


async def test_resolution_uses_temporary_isolated_pip_without_installing_the_sdk(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PIP_EXTRA_INDEX_URL", "https://ambient.invalid/")
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-secret")
    executor = ReportExecutor()
    result = await SDKResolver(tmp_path, executor=executor).resolve(
        runtime_plan(), InstallationSettings(), proxy="http://127.0.0.1:9999"
    )
    assert result.reference == runtime_plan().reference
    assert len(executor.calls) == 2
    argv, stage, options = executor.calls[-1]
    assert {"--dry-run", "--ignore-installed", "--isolated", "--only-binary=:all:"} <= set(argv)
    assert argv[-1] == "langchain-deepseek==1.1.0"
    assert options["env"]["ALL_PROXY"] == "http://127.0.0.1:9999"
    if sys.platform == "win32":
        assert options["env"]["PROCESSOR_ARCHITECTURE"] == platform.machine()
    assert "OPENAI_API_KEY" not in options["env"] and "PIP_EXTRA_INDEX_URL" not in options["env"]
    assert not stage.exists()
    assert not list((tmp_path / "provider-runtimes").glob("sdk_*"))


@pytest.mark.parametrize("cancel", [False, True])
async def test_resolution_failure_or_cancellation_removes_owned_staging(tmp_path, cancel):
    executor = ReportExecutor(fail=not cancel, cancel=cancel)
    with pytest.raises(asyncio.CancelledError if cancel else ServiceError):
        await SDKResolver(tmp_path, executor=executor).resolve(
            runtime_plan(), InstallationSettings()
        )
    assert not executor.calls[0][1].exists()
    assert not list((tmp_path / "provider-runtimes").glob("sdk_*"))


def test_cli_writes_reviewable_plan_without_installing_or_overwriting(
    tmp_path, monkeypatch, capsys
):
    async def resolve(self, seed, limits, **kwargs):
        return runtime_plan()

    monkeypatch.setattr(SDKResolver, "resolve", resolve)
    output = tmp_path / "plan.json"
    main(["resolve", "chatdeepseek", "--output", str(output), "--data-dir", str(tmp_path)])
    assert json.loads(output.read_text(encoding="utf-8")) == runtime_plan().model_dump(mode="json")
    assert json.loads(capsys.readouterr().out)["action"] == "resolve"
    before = output.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(["resolve", "chatdeepseek", "--output", str(output)])
    assert error.value.code == 1
    assert output.read_bytes() == before


@pytest.mark.parametrize(
    "arguments",
    [
        ["resolve", "chatdeepseek"],
        ["validate", "chatdeepseek", "--output", "unused.json"],
    ],
)
def test_cli_requires_output_only_for_resolution(arguments):
    with pytest.raises(SystemExit) as error:
        main(arguments)
    assert error.value.code == 2
