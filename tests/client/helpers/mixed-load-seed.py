"""Create isolated UI history fixtures; never operate on the developer profile."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
from sqlalchemy import insert

from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.configuration.files import ConfigurationDocument
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.config import AppSettings
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import ContentBlock, SessionCreate, UserInput
from zeekagent.domain.runs import RunCancel, TurnCreate
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app


def fixture_paths():
    root = Path(sys.argv[1]).resolve()
    allowed = Path(__file__).resolve().parents[3] / ".dev/studio-client/tmp"
    root.relative_to(allowed.resolve())
    root.mkdir(parents=True, exist_ok=True)
    profile = root / "profile"
    project = root / "projects"
    project.mkdir()
    return root, profile, project


async def main():
    root, profile, project = fixture_paths()
    settings = AppSettings(data_dir=profile / "core-dev")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            serial = 0

            async def post(path, value):
                nonlocal serial
                serial += 1
                response = await client.post(
                    "/api/v1" + path, json=value, headers={"Idempotency-Key": f"seed-{serial}"}
                )
                response.raise_for_status()
                return response.json()

            async def session(name):
                folder = project / name
                folder.mkdir()
                page = """<!doctype html><html><head><meta charset="utf-8">
<title>Mixed load lab</title>
<style>body{background:#101e31;color:#d7eeff;font:18px sans-serif;padding:24px}
button{padding:12px;background:#4db8ec;border:0;border-radius:8px}
canvas{display:block;margin-top:16px;border:1px solid #356}</style></head>
<body><h1>Mixed load browser fixture</h1><button id="step">Advance</button><p id="count">0</p>
<canvas width="900" height="500"></canvas><script>
window.clicks=0;window.keys=0;window.frames=0;
step.onclick=()=>{count.textContent=String(++clicks);localStorage.saved=String(clicks)};
onkeydown=e=>{if(e.isTrusted) keys++};
const c=document.querySelector('canvas'),ctx=c.getContext('2d');
function draw(){frames++;ctx.fillStyle='#101e31';ctx.fillRect(0,0,900,500);
for(let i=0;i<160;i++){ctx.fillStyle='hsl('+i*13+' 70% 65%)';ctx.beginPath();
ctx.arc((i*83+frames*2)%900,250+Math.sin(i+frames/30)*200,4,0,Math.PI*2);ctx.fill()}
requestAnimationFrame(draw)}draw();</script></body></html>"""
                (folder / "index.html").write_text(page, encoding="utf-8")
                workspace = await post("/workspaces", {"root_path": str(folder), "name": name})
                created = await ResourceService(
                    app.state.connections.business,
                    app.state.working_copies.allocate,
                    verify_agent=app.state.agents.validate_main,
                ).create_session(
                    SessionCreate(
                        workspace_id=workspace["id"],
                        title=name,
                        execution_mode="trusted_local",
                    ),
                    f"fixture-session-{serial}",
                )
                value = created.body
                job = await app.state.jobs.claim_next({"working_copy"})
                await app.state.jobs.finish(
                    job, "succeeded", result=await app.state.working_copies.execute(job)
                )
                return value

            history_session = await session("Mixed load - long history")
            history = HistoryService(app.state.connections.business)
            for index in range(240):
                async with app.state.connections.business.transaction() as transaction:
                    turn = await history.record_turn(
                        transaction,
                        history_session["id"],
                        UserInput(
                            content_blocks=[
                                {
                                    "type": "text",
                                    "text": (
                                        f"Synthetic history item {index + 1}: inspect the report."
                                    ),
                                }
                            ]
                        ),
                    )
                    sections = "\n\n".join(
                        f"### Observation {part}\n\n"
                        + (
                            "A generated history fixture measures rendering, "
                            "scrolling and retained memory. "
                        )
                        * 5
                        + "\n\n```typescript\nexport const sample = { ready: true, index: "
                        + str(index)
                        + " };\n```"
                        for part in range(6)
                    )
                    await history.record_message(
                        transaction,
                        history_session["id"],
                        "assistant",
                        [
                            ContentBlock(
                                type="text", text=f"## Synthetic response {index + 1}\n\n{sections}"
                            )
                        ],
                        turn_id=turn.id,
                    )
            accepted = await app.state.runs.create_turn(
                history_session["id"],
                TurnCreate(
                    input=UserInput(
                        content_blocks=[
                            {
                                "type": "text",
                                "text": (
                                    "Synthetic large Diff fixture; "
                                    "no real verification result is asserted."
                                ),
                            }
                        ]
                    )
                ),
                "fixture-diff",
            )
            artifacts = []
            for variant in ("before", "after"):
                data = "".join(
                    f"{i:06d} | {variant} | A unique observation "
                    "for the isolated mixed-load report. "
                    + "No production data is present. " * 2
                    + "\n"
                    for i in range(40000)
                ).encode()
                response = await client.post(
                    "/api/v1/artifacts",
                    files={"file": ("large-report.md", data, "text/markdown")},
                    data={"purpose": "evidence", "session_id": history_session["id"]},
                    headers={"Idempotency-Key": variant},
                )
                response.raise_for_status()
                artifacts.append(response.json())
            before, after = artifacts

            def state(artifact):
                return {
                    "kind": "file",
                    "digest": artifact["digest"],
                    "byte_length": artifact["byte_length"],
                    "executable": False,
                }

            op = Operation(
                id="operation_mixed_fixture",
                created_at=utc_now(),
                updated_at=utc_now(),
                run_id=accepted.body["run_id"],
                job_id=None,
                generation=1,
                action_digest="sha256:" + "e" * 64,
                normalized_action={
                    "tool": "write_file",
                    "changes": [
                        {
                            "path": "large-report.md",
                            "before_state": state(before),
                            "after_state": state(after),
                        }
                    ],
                },
                target={"path": "large-report.md"},
                execution_context={
                    "mode": "trusted_local",
                    "working_copy_id": history_session["working_copy_id"],
                },
                status="succeeded",
                result={
                    "before_file_artifact_id": before["id"],
                    "after_file_artifact_id": after["id"],
                },
            )
            async with app.state.connections.business.transaction() as tx:
                await tx.connection.execute(
                    insert(operations).values(
                        id=op.id,
                        version=op.version,
                        owner_key=op.run_id,
                        logical_key=op.id,
                        run_id=op.run_id,
                        job_id=None,
                        status=op.status,
                        snapshot_json=op.model_dump(mode="json"),
                    )
                )
            run = await app.state.runs.get(op.run_id)
            await app.state.runs.cancel(
                op.run_id,
                RunCancel(expected_version=run.version, expected_generation=run.generation),
                run.version,
                "cancel-fixture",
            )
            await app.state.runs.finish(
                op.run_id, 1, "cancelled", "Synthetic UI fixture, not an executed task."
            )
            tasks = [await session(f"Mixed load - task {i + 1}") for i in range(5)]
            credential = await post(
                "/credentials",
                {
                    "source": "env",
                    "kind": "provider_api_key",
                    "env_var": "STUDIO_MIXED_KEY",
                    "write_scope": {"scope": "user"},
                },
            )
            config = {
                "settings": {
                    "default_model_ref": "fixture/mixed-model",
                    "limits": {"concurrent_runs": 5, "concurrent_model_requests": 10},
                },
                "providers": {
                    "fixture": {
                        "enabled": True,
                        "definition": {
                            "name": "fixture",
                            "protocol": "openai_chat",
                            "base_url": sys.argv[2],
                            "credential_ref": credential["id"],
                            "model_profiles": [
                                {
                                    "name": "mixed-model",
                                    "context_window_tokens": 1048576,
                                    "max_output_tokens": 8192,
                                    "vision": False,
                                    "reasoning": False,
                                    "tool_calling": True,
                                    "structured_output": True,
                                }
                            ],
                        },
                    }
                },
            }
            ConfigurationDocument.model_validate(config)
            (settings.data_dir / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
            (root / "fixture.json").write_text(
                json.dumps(
                    {
                        "history": history_session,
                        "diff_run": op.run_id,
                        "tasks": tasks,
                        "history_messages": 480,
                        "diff_rows": 80000,
                    }
                ),
                encoding="utf-8",
            )
    print("Isolated mixed-load fixture prepared.")


asyncio.run(main())
