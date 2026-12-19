"""A network review precedes isolated process dispatch and remains revocable."""

import json

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, workspace_session
from tests.runtime.test_shell_tools import admit_review, approve
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.sandbox import SandboxSettings


@pytest.mark.parametrize(
    "decision,private,remember",
    [
        ("approve", False, False),
        ("reject", False, False),
        ("approve", True, False),
        ("approve", False, True),
    ],
)
async def test_isolated_shell_network_scope_is_reviewed_before_process_start(
    execution, tmp_path, monkeypatch, decision, private, remember
):
    runs, driver, _, _, path, document = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await workspace_session(execution, tmp_path / "project", backend="isolated")
    driver.settings.sandbox = SandboxSettings(enabled=True, image="sha256:" + "a" * 64)
    document["settings"]["sandbox"] = driver.settings.sandbox.model_dump(mode="json")
    path.write_text(json.dumps(document))
    called = []

    async def run_container(self, argv, cwd, sink, **kwargs):
        assert len(self.network_targets) == 1
        await self.authorize_network(self.network_targets[0])
        called.append(self.network_targets[0].model_dump(mode="json"))
        await kwargs["started"](-1)
        return ProcessResult(0, "completed", b"authorized network", b"")

    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools.probe_image",
        lambda _: None,
    )
    monkeypatch.setattr(
        "zeekagent.adapters.processes.internal.integrations.container_process.ContainerExecutor.run",
        run_container,
    )
    requests = install_transport(
        execution,
        [
            (
                "run_shell",
                {
                    "command": "echo network",
                    "network_targets": [
                        {"host": "example.com", "port": 443, "allow_private": private}
                    ],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("network"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", current
    assert called == [] and not driver.processes.active
    service = ApprovalService(runs.database)
    service.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    page = await service.list(
        run_id=run.id, job_id=None, status="pending", limit=50, cursor=None, snapshot_cursor=None
    )
    (review,) = page.items
    assert review.target == {
        "purpose": "container_egress",
        "host": "example.com",
        "port": 443,
        "allow_private": private,
    }
    assert review.high_risk is private
    assert review.allowed_decisions == ["approve", "reject"]
    if remember:
        result = await service.decide(
            review.id,
            ApprovalDecision(
                expected_version=review.request_version,
                decision="approve",
                action_digest=review.action_digest,
                grant_scope="session",
            ),
            review.version,
            "remember-network",
        )
        await admit_review(execution, result.body)
    else:
        await approve(execution, service, review, decision)
    await driver.execute(await runs.claim("network-resume"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(called) == (1 if decision == "approve" else 0)
    if remember:
        requests.clear()
        next_run = await accept(runs, session, "second-network")
        await driver.execute(await runs.claim("remembered-network"))
        assert (await runs.get(next_run.id)).status == "succeeded"
        assert len(called) == 2
        reviews = await service.list(
            run_id=next_run.id,
            job_id=None,
            status=None,
            limit=50,
            cursor=None,
            snapshot_cursor=None,
        )
        assert reviews.items == []


async def test_host_shell_rejects_a_declaration_it_cannot_enforce(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await AgentService(runs.database, driver.settings).create(
        AgentCreate(
            write_scope={"scope": "user"},
            definition={
                "name": "zeekagent",
                "type": "main",
                "extends": "builtin",
                "permission": "full",
            },
        ),
        "host-build",
    )
    calls = install_transport(
        execution,
        [
            (
                "run_shell",
                {
                    "command": "echo denied",
                    "network_targets": [{"host": "example.com", "port": 443}],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("host-network"))
    assert (await runs.get(run.id)).status == "succeeded"
    result = next(item for item in calls[-1]["messages"] if item["role"] == "tool")
    assert "Network target enforcement requires isolated execution" in result["content"]
    assert not driver.processes.active
