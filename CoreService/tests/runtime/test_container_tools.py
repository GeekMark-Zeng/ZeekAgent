"""Isolated runs select their container executor and retain file/output operation identities."""

import json

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    ProcessResult,
)


async def test_isolated_shell_routes_only_to_container_and_keeps_snapshot_receipt(
    execution, tmp_path, monkeypatch
):
    runs, driver, _, _, path, document = execution
    session = await workspace_session(execution, tmp_path / "project", backend="isolated")
    driver.settings.sandbox = SandboxSettings(enabled=True, image="sha256:" + "a" * 64)
    document["settings"]["sandbox"] = driver.settings.sandbox.model_dump(mode="json")
    path.write_text(json.dumps(document))
    invocations = []

    def probe(settings):
        assert settings.image == "sha256:" + "a" * 64

    async def run_container(self, argv, cwd, sink, **kwargs):
        invocations.append((argv, cwd, self.settings))
        await kwargs["started"](-1)
        (cwd / "generated.txt").write_text("container-result")
        await sink("stdout", b"container output")
        return ProcessResult(0, "completed", b"container output", b"")

    async def no_native(*args, **kwargs):
        raise AssertionError("An isolated command must not use the native executor.")

    monkeypatch.setattr("zeekagent.modules.agent.internal.runtime.shell_tools.probe_image", probe)
    monkeypatch.setattr(
        "zeekagent.modules.capabilities.processes.internal.integrations.container_process.ContainerExecutor.run",
        run_container,
    )
    monkeypatch.setattr(
        "zeekagent.modules.capabilities.processes.internal.integrations.native_process.NativeExecutor.run",
        no_native,
    )
    requests = install_transport(execution, [("run_shell", {"command": "echo container"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("container"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(invocations) == 1 and invocations[0][0] == ["/bin/sh", "-c", "echo container"]
    (operation,) = await effect_rows(runs, run.id)
    assert operation["execution_context"]["mode"] == "isolated"
    assert operation["execution_context"]["environment_id"].startswith("zeek-")
    assert operation["status"] == "succeeded"
    assert "after_snapshot_id" in operation["result"]
    copy, *_ = await services(execution, session)
    assert (tmp_path / "project" / "generated.txt").read_text() == "container-result"
    assert (
        json.loads(
            next(item for item in requests[-1]["messages"] if item["role"] == "tool")["content"]
        )["stdout"]
        == "container output"
    )


async def test_disabled_sandbox_never_falls_back_to_native_command(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", backend="isolated")

    async def no_native(*args, **kwargs):
        raise AssertionError("A missing sandbox cannot fall back to host execution.")

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.processes.internal.integrations.native_process.NativeExecutor.run",
        no_native,
    )
    requests = install_transport(execution, [("run_shell", {"command": "echo denied"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("container"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert "sandbox" in result["content"]
