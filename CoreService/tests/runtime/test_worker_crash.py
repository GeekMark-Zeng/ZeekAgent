"""Hard process exits leave native checkpoints and partial public records recoverable."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.capabilities.processes.internal.integrations.process_flags import (
    creation_flags,
)
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.connections import Connections

PROJECT = Path(__file__).resolve().parents[2]
CHILD = r"""
import asyncio, json, os, sys
from pathlib import Path
import httpx, httpx2
from tests.session_seeds import seed_session
from tests.integrations.test_models import event
from tests.runtime.test_file_tools import tool_stream
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.config import AppSettings

mode = sys.argv[2]
ready = asyncio.Event()
identity = {}
client = None
parent_calls = 0


class CrashStream(httpx2.AsyncByteStream):
    async def __aiter__(self):
        yield event(
            {
                "id": "partial",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "Partial"},
                        "finish_reason": None,
                    }
                ],
            }
        ).encode()
        await ready.wait()
        for _ in range(100):
            params = {}
            if mode == "delegate":
                invocations = (await client.get(
                    f"/api/v1/runs/{identity['run_id']}/invocations"
                )).json()["items"]
                children = [item for item in invocations if item["kind"] == "subagent"]
                if not children:
                    await asyncio.sleep(0.05)
                    continue
                params["invocation_id"] = children[0]["id"]
            messages = (
                await client.get(
                    f"/api/v1/sessions/{identity['session_id']}/messages", params=params
                )
            ).json()["items"]
            if any(
                message["role"] == "assistant"
                and (
                    "Partial" in json.dumps(message["content_blocks"])
                    or (mode == "stream" and message["status"] == "streaming")
                )
                for message in messages
            ):
                os._exit(42)
            await asyncio.sleep(0.05)
        os._exit(44)


async def respond(request):
    global parent_calls
    if mode == "delegate":
        payload = json.loads(request.content)
        prompt = json.dumps(payload["messages"][0]["content"])
        if "Do not assume access to the parent conversation" not in prompt:
            parent_calls += 1
            if parent_calls > 1:
                await asyncio.Event().wait()
            calls = [("start_agent_task", {
                "title": "Inspect crash recovery", "purpose": "analysis",
                "task": "Analyze the task", "acceptance_criteria": ["Return supported findings."],
            })]
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"},
                content=tool_stream(calls).encode(),
            )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, stream=CrashStream(),
        )
    if mode != "stream":
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=tool_stream([("ask_user", {"prompt": "Continue after restart?"})]).encode(),
        )
    return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, stream=CrashStream())


async def main():
    global client
    app = create_app(
        AppSettings(data_dir=Path(sys.argv[1])), model_transport=httpx2.MockTransport(respond)
    )
    async with app.router.lifespan_context(app):
        if mode == "question":
            original = app.state.runs.set_waiting

            async def crash_before_projection(run_id, generation, status, reason):
                if status == "waiting_input":
                    await ready.wait()
                    os._exit(42)
                return await original(run_id, generation, status, reason)

            app.state.runs.set_waiting = crash_before_projection
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as instance:
            client = instance
            session = (
                await seed_session(
                    client,
                    headers={"Idempotency-Key": "session"},
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                )
            ).json()
            result = (
                await client.post(
                    f"/api/v1/sessions/{session['id']}/turns",
                    headers={"Idempotency-Key": "turn"},
                    json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
                )
            ).json()
            identity.update(run_id=result["run_id"], session_id=session["id"])
            print(json.dumps(identity), flush=True)
            ready.set()
            if mode == "expired":
                for _ in range(200):
                    state = (await client.get(f"/api/v1/runs/{identity['run_id']}")).json()
                    if state["status"] == "waiting_input":
                        os._exit(42)
                    await asyncio.sleep(0.05)
            await asyncio.sleep(15)
    os._exit(45)


asyncio.run(main())
"""


@pytest.mark.parametrize("mode", ["stream", "question", "expired", "delegate"])
async def test_hard_worker_exit_preserves_history_and_can_continue_same_run(tmp_path, mode):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    # This model fixture tests crash recovery, not compression or summary formatting.
    # Keep room for the actual tool catalog, bundled skills and recovered task receipts.
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    crashed = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", CHILD, str(tmp_path), mode],
        cwd=PROJECT,
        capture_output=True,
        timeout=25,
        creationflags=creation_flags(),
    )
    assert crashed.returncode == 42, crashed.stderr.decode(errors="replace")
    identity = json.loads(crashed.stdout)
    if mode == "expired":
        connections = Connections(AppSettings(data_dir=tmp_path))
        await connections.open()
        try:
            async with connections.business.engine.connect() as connection:
                from sqlalchemy import select

                from zeekagent.modules.storage.internal.persistence.run_tables import runs

                snapshot = await connection.scalar(
                    select(runs.c.snapshot_json).where(runs.c.id == identity["run_id"])
                )
            await connections.saver.adelete_thread(snapshot["thread_id"])
        finally:
            await connections.close()
    requests = []

    async def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        content = chat_stream()
        if mode == "delegate" and "Do not assume access to the parent conversation" not in str(
            payload["messages"][0]
        ):
            from tests.runtime.test_file_tools import tool_stream
            from zeekagent.modules.storage.internal.persistence.agent_task_repository import (
                AgentTaskRepository,
            )

            current = await app.state.runs.get(identity["run_id"])
            (task,) = await AgentTaskRepository(
                app.state.connections.business, current.development_id
            ).list()
            observed = json.dumps([item for item in payload["messages"] if item["role"] == "tool"])
            if task.status in {"queued", "running", "cancelling"}:
                content = tool_stream([("wait_agent_tasks", {"timeout_seconds": 1})])
            elif task.invocation_id not in observed:
                content = tool_stream([("get_agent_tasks", {"task_ids": [task.id]})])
            elif task.status != "accepted":
                content = tool_stream(
                    [
                        (
                            "reply_agent_task",
                            {
                                "task_id": task.id,
                                "expected_revision": task.revision,
                                "action": "accept"
                                if task.status == "succeeded" or task.result.get("main_takeover")
                                else "takeover",
                            },
                        )
                    ]
                )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            # The HTTP service is available during reconciliation. Verify the settled
            # recovery outcome explicitly without forcing unrelated checkpoint reads at startup.
            async with asyncio.timeout(8):
                while True:
                    state = (await client.get("/api/v1/hyperagent")).json()
                    if not (state.get("startup_recovery") or {}).get("remaining"):
                        break
                    await asyncio.sleep(0.02)
            run = (await client.get(f"/api/v1/runs/{identity['run_id']}")).json()
            if mode == "expired":
                assert run["status"] == "recovery_required"
                assert (await client.get("/api/v1/health")).json()["status"] == "ok"
                session = (
                    await seed_session(
                        client,
                        headers={"Idempotency-Key": "another"},
                        json={"workspace_id": None, "execution_mode": "trusted_local"},
                    )
                ).json()
                accepted = (await create_turn(client, session["id"], "another")).json()
                # Recovery correctness does not impose the generic eight-second polling deadline.
                final = await wait_status(
                    client, accepted["run_id"], {"succeeded", "failed"}, timeout_seconds=20
                )
                assert final["status"] == "succeeded"
                assert len(requests) == 1
                return
            assert run["status"] == ("waiting_input" if mode == "question" else "paused"), run
            assert run["checkpoint_sync"] == "confirmed"
            assert not requests
            attempts = (await client.get(f"/api/v1/runs/{run['id']}/attempts")).json()["items"]
            assert all(item["status"] != "running" for item in attempts)
            if mode == "question":
                question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()[
                    "items"
                ][0]
                response = await client.post(
                    f"/api/v1/runs/{run['id']}/inputs",
                    headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "answer"},
                    json={
                        "kind": "answer",
                        "question_id": question["id"],
                        "expected_generation": run["generation"],
                        "input": {"content_blocks": [{"type": "text", "text": "Continue"}]},
                    },
                )
            else:
                response = await client.post(
                    f"/api/v1/runs/{run['id']}/resume",
                    headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "continue"},
                    json={
                        "action": "continue",
                        "expected_version": run["version"],
                        "expected_generation": run["generation"],
                        "checkpoint_ref": run["checkpoint_ref"],
                    },
                )
            assert response.status_code == 202, response.text
            final = await wait_status(
                client,
                run["id"],
                {"succeeded", "failed", "recovery_required"},
                database=app.state.connections.business,
            )
            assert final["status"] == "succeeded", final
            assert final["generation"] == run["generation"]
            assert len(requests) >= 3 if mode == "delegate" else len(requests) == 1
            children = [
                item
                for item in (await client.get(f"/api/v1/runs/{run['id']}/invocations")).json()[
                    "items"
                ]
                if item["kind"] == "subagent"
            ]
            history = (
                await client.get(
                    f"/api/v1/sessions/{identity['session_id']}/messages",
                    params={"invocation_id": children[0]["id"]} if mode == "delegate" else {},
                )
            ).json()["items"]
            if mode in {"stream", "delegate"}:
                partial = [
                    item
                    for item in history
                    if "Partial" in json.dumps(item["content_blocks"])
                    or (
                        mode == "stream"
                        and item["role"] == "assistant"
                        and item["status"] == "failed"
                    )
                ]
                assert len(partial) == 1 and partial[0]["status"] == "failed"
                assert "Partial" not in json.dumps(requests[0]["messages"])
                if mode == "delegate":
                    assert len(children) == 1 and children[0]["status"] == "succeeded"
            else:
                assert (
                    len((await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"])
                    == 1
                )
