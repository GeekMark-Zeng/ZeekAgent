"""Create a cold current-26 profile through the real app, with an answered native interrupt."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import httpx2

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.api.test_external_writes import writer_session
from tests.api.test_run_execution import ProviderProbe, create_turn, wait_status
from tests.integration.test_models import binding
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.service.bootstrap import create_app

NOTE = "First committed attachment.\n" * 128
ANSWER = "Keep the note as it is."


async def _publish_fragments(app) -> None:
    from sqlalchemy import text

    from zeekagent.adapters.storage.internal.application.message_streams import (
        MessageStreams,
        StreamFragment,
    )

    database = app.state.connections.business
    async with database.engine.connect() as connection:
        attempt = await connection.scalar(
            text(
                "SELECT s.attempt_id FROM zeek_message_streams s JOIN zeek_attempts a "
                "ON s.attempt_id=a.id WHERE a.status='running'"
            )
        )
    if attempt:
        # Use the legacy stream journal itself. The oversized event identities
        # deliberately span several independently compressed archive blocks.
        await MessageStreams(database).append(
            attempt,
            [
                StreamFragment(
                    event_key=f"fixture-{'x' * 512}-{n}", block_index=0, kind="text", text="x"
                )
                for n in range(300)
            ],
        )


async def _interrupt_probe(app, client, *, with_operation: bool) -> None:
    from tests.api.test_job_approvals import operation
    from tests.api.test_provider_tests import submit

    available = (await client.get("/api/v1/providers")).json()["items"]
    (provider,) = [item for item in available if item["enabled"]]
    jobs = app.state.jobs
    claim = jobs.claim_next
    # Use real admission, lease and interruption, without a provider HTTP request.
    with patch.object(jobs, "claim_next", AsyncMock(return_value=None)):
        accepted = await submit(client, provider)
        assert accepted.status_code == 202
        lease = await claim({"provider_test"})
        assert lease and lease.job.id == accepted.json()["job_id"]
        if with_operation:
            await operation(app, lease)
        await jobs.finish(lease, "recovery_required")


async def capture(
    root: Path,
    *,
    answer: bool = True,
    finished: bool = False,
    state: str = "",
    endpoint: str | None = None,
) -> Path:
    prune = state == "pruned"
    pre_harness = state in {"pre-harness", "pre-harness-paused"}
    metadata = state in {"metadata", "pre-harness"}
    fragments = state == "fragments"
    withdrawn = state == "withdrawn_approval"
    if withdrawn:
        state = "waiting_approval"
    if state == "pre-harness-paused":
        state = "paused"
    interrupted = state in {"probe", "probe-operation", "probe-workspace", "probe-pin"}
    has_operation = state == "probe-operation"
    if prune or metadata or interrupted or fragments:
        state, finished = "", True
    profile = root / "profile"
    profile.mkdir()
    project = root / "project"
    definition = binding("openai_chat").provider.model_dump(mode="json")
    if endpoint:
        definition["base_url"] = endpoint
    model = definition["model_profiles"][0]
    model["context_window_tokens"] = 32768 + model["max_output_tokens"]
    configuration = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    (profile / "config.yaml").write_text(json.dumps(configuration), encoding="utf-8")
    probe = ProviderProbe()
    probe.outputs = (
        []
        if finished
        else [
            tool_stream([("write_file", {"path": "note.txt", "content": NOTE})]),
            tool_stream([("ask_user", {"prompt": "Keep the note?"})]).replace("call_0", "call_1"),
        ]
    )
    original = root / "external.txt"
    if state == "waiting_approval":
        original.write_text("No permission yet.", "utf-8")
        probe.outputs = [tool_stream([("read_file", {"path": str(original)})])]

    async def respond(request):
        if fragments:
            await _publish_fragments(app)
        if state == "paused":
            return httpx2.Response(
                400,
                json={
                    "error": {
                        "message": "Input exceeds context window",
                        "type": "invalid_request_error",
                        "code": "context_length_exceeded",
                        "param": "messages",
                    }
                },
            )
        return await probe.handle(request)

    crash = nullcontext()
    if state == "recovery_required":
        from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
            OperationService,
        )

        save = OperationService.record_result

        async def lost(self, lease, status, result):
            if (
                status == "succeeded"
                and lease.operation.normalized_action.get("tool") == "write_file"
            ):
                raise OSError("Interrupted receipt")
            return await save(self, lease, status, result)

        crash = patch.object(OperationService, "record_result", lost)
    app = create_app(AppSettings(data_dir=profile), model_transport=httpx2.MockTransport(respond))
    with patch.dict(os.environ, {"ZEEK_USER_HOME": str(root / "home")}), crash:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
            ) as client,
        ):
            if state == "waiting_approval":
                response = await client.post(
                    "/api/v1/agents",
                    headers={"Idempotency-Key": "reader"},
                    json={
                        "write_scope": {"scope": "user"},
                        "definition": {
                            "name": "zeekagent",
                            "type": "main",
                            "description": "Await human approval.",
                            "permission": "full",
                            "system_prompt": "Read the requested file.",
                            "tools": ["read_file"],
                        },
                    },
                )
                assert response.status_code == 201
            session = (await writer_session(client, project, "author")).json()
            if metadata:
                from tests.session_seeds import seed_session

                hidden = project / ".zeek"
                hidden.mkdir(exist_ok=True)
                (hidden / "old-note.txt").write_text("Historical bytes only.", encoding="utf-8")
                other = await seed_session(
                    client,
                    headers={"Idempotency-Key": "legacy-metadata"},
                    json={
                        "workspace_id": session["workspace_id"],
                        "permission_level": "workspace_readonly",
                        "execution_mode": "trusted_local",
                    },
                )
                assert other.status_code == 201
                session = other.json()
                async with asyncio.timeout(8):
                    while True:
                        saved = await client.get(
                            f"/api/v1/working-copies/{session['working_copy_id']}"
                        )
                        if saved.json()["status"] == "ready":
                            break
                        await asyncio.sleep(0.05)
            request = "Say hello." if finished else "Write a note and ask whether to keep it."
            # Preserve the old no-policy path through real development admission,
            # graph execution, serialization and checkpoint retention.
            policy = (
                patch.object(HarnessPolicy, "select", return_value=None)
                if pre_harness
                else nullcontext()
            )
            with policy:
                response = await create_turn(client, session["id"], "note", text=request)
            assert response.status_code == 202
            run = await wait_status(
                client,
                response.json()["run_id"],
                {
                    "waiting_input",
                    "failed",
                    "succeeded",
                    "recovery_required",
                    "paused",
                    "waiting_approval",
                },
            )
            expected = state or ("succeeded" if finished else "waiting_input")
            assert run["status"] == expected, (run["status"], run.get("reason"))
            if interrupted:
                await _interrupt_probe(app, client, with_operation=has_operation)
            if prune:
                from zeekagent.service.internal.application.checkpoint_retention import (
                    CheckpointRetention,
                )

                service = CheckpointRetention(
                    app.state.connections.business, app.state.connections.saver, 2
                )
                assert (await service.prune()).removed > 0
            if expected in {"waiting_input", "recovery_required"}:
                assert (project / "note.txt").read_text("utf-8") == NOTE
            if state == "waiting_approval":
                assert "No permission yet." not in json.dumps(probe.requests)
                if withdrawn:
                    (approval,) = run["pending_approval_ids"]
                    cancelled = await client.post(
                        f"/api/v1/runs/{run['id']}/cancel",
                        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "retire"},
                        json={
                            "expected_version": run["version"],
                            "expected_generation": run["generation"],
                        },
                    )
                    assert cancelled.status_code == 202
                    await wait_status(client, run["id"], {"cancelled"})
                    old = (
                        (await client.get("/api/v1/approvals/" + approval))
                        .raise_for_status()
                        .json()
                    )
                    assert old["status"] == "superseded"
            # Simulate shutdown with an admitted input that no worker has claimed yet.
            if answer and expected == "waiting_input":
                app.state.runs.claim = AsyncMock(return_value=None)
                endpoint = f"/api/v1/runs/{run['id']}"
                questions = (await client.get(endpoint + "/questions")).json()["items"]
                accepted = await client.post(
                    endpoint + "/inputs",
                    headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "saved-answer"},
                    json={
                        "kind": "answer",
                        "expected_generation": run["generation"],
                        "question_id": questions[0]["id"],
                        "input": {"content_blocks": [{"type": "text", "text": ANSWER}]},
                    },
                )
                assert accepted.status_code == 202
    return profile / "zeek.db"


def stopped_copy(source: Path) -> Path:
    # The eventual owner and its independent backup must agree byte for byte.
    # SQLite's online backup operation can rewrite the file header.
    for suffix in ("-wal", "-shm", "-journal"):
        assert not Path(str(source) + suffix).exists()
    copy = source.parent.parent / "stopped.db"
    with source.open("rb") as reader, copy.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
    return copy


def export_case(directory: Path) -> None:
    from tooling.migration.checkpoint_archive import export_checkpoints

    directory.mkdir()
    db_path = stopped_copy(asyncio.run(capture(directory)))
    with (directory / "records.ndjson").open("xb") as output:
        manifest = export_checkpoints(db_path, output)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    print(manifest["counts"])


if __name__ == "__main__":
    if len(sys.argv) == 2:
        export_case(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory(prefix="zeek-handoff-") as scratch:
            export_case(Path(scratch) / "case")
