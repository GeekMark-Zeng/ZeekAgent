"""Continue an explicitly compressed legacy conversation after a cold conversion."""

import asyncio
import json
import os
import shutil

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import ProviderProbe, create_turn, wait_status
from tests.compatibility.native_service import local_model, native_client, resource
from tests.compatibility.rust_history.current26 import stopped_copy
from tests.compatibility.rust_history.test_coordination import activate
from tests.compatibility.test_native_manual_context import exchange, follow, summary_call
from tests.integration.test_models import binding
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native service and offline converter."
)

EARLY = "Compare the red and blue inventory labels."
RECENT = "Record which labels are current."
DECISION = "Use blue for all new inventory."
SUMMARY = {"narrative": DECISION, "facts": [], "constraints": [], "open_tasks": []}


async def capture(root, endpoint, automatic):
    original = root / "original"
    original.mkdir()
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["base_url"] = endpoint
    config = {
        "settings": {
            "default_model_ref": "test/test-model",
            "context": {"automatic_compression": automatic, "recent_turns": 1},
        },
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    (original / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    probe = ProviderProbe()

    async def respond(request):
        body = json.loads(request.content)
        if "ConversationSummary" in str(body) or "Summarize the supplied conversation" in str(body):
            stream = (
                json_stream(SUMMARY)
                if body.get("response_format")
                else tool_stream([("ConversationSummary", SUMMARY)])
            )
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"}, content=stream.encode()
            )
        return await probe.handle(request)

    settings = AppSettings(data_dir=original)
    app = create_app(settings, model_transport=httpx2.MockTransport(respond))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        started = await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "session"},
        )
        session = started.json()["id"]
        old = EARLY + (" Inventory" * 1300 if automatic else "")
        for index, text in enumerate((old, RECENT)):
            if index and automatic:
                settings.max_request_bytes = 8192
            probe.outputs.append(json_stream(decision("question")))
            sent = await create_turn(client, session, f"question-{index}", text=text)
            await wait_status(client, sent.json()["run_id"], {"succeeded"}, timeout_seconds=20)
        path = "/api/v1/sessions/" + session
        observed = (await client.get(path + "/context")).raise_for_status().json()
        before = (await client.get(path + "/messages")).raise_for_status().json()["items"]
        if not automatic:
            endpoint = path + "/context/compressions"
            version = observed["version"]
            headers = {"If-Match": f'"{version}"', "Idempotency-Key": "preview"}
            preview = await client.post(
                endpoint,
                headers=headers,
                json={"expected_context_version": version, "action": "preview"},
            )
            assert preview.status_code == 200, preview.text
            plan = preview.json()["preview"]
            assert plan["source_message_ids"] == [row["id"] for row in before[:2]]
            applied = await client.post(
                endpoint,
                headers={**headers, "Idempotency-Key": "apply"},
                json={
                    "expected_context_version": version,
                    "action": "apply",
                    "preview_id": plan["id"],
                },
            )
            assert applied.status_code == 200, applied.text
        window = (await client.get(path + "/context/window")).raise_for_status().json()
        assert any(d["code"] == "context_summary_reused" for d in window["diagnostics"])
    assets = root / "assets"
    assets.mkdir()
    shutil.copyfile(original / "config.yaml", assets / "config.yaml")
    shutil.copytree(original / "blobs", assets / "blobs")
    return stopped_copy(original / "zeek.db"), assets, "/sessions/" + session, before


@pytest.mark.parametrize("automatic", [True, False], ids=["automatic", "manual"])
def test_converted_summary_retains_the_older_instruction_and_latest_message(tmp_path, automatic):
    def reply(method, route, body):
        assert method == "POST" and route == "/v1/chat/completions"
        assert body["model"] == "test-model" and body["max_completion_tokens"] == 128
        return exchange(body)

    with local_model(reply) as (url, calls):
        db, assets, path, history = asyncio.run(capture(tmp_path, url, automatic))
        target = activate(tmp_path, db, assets)
        with native_client(target) as client:
            rows = resource(client, path + "/messages")["items"]
            assert [row["content_digest"] for row in rows] == [
                row["content_digest"] for row in history
            ]
            window = resource(client, path + "/context/window")
            assert_design_schema("SessionContextWindow", window)
            assert any(d["code"] == "context_summary_reused" for d in window["diagnostics"]), window
            assert not calls
        with native_client(target) as client:
            follow(client, path, "Which labels should we use next?")
            assert not any(summary_call(body) for _, _, body in calls)
            projected = calls[-1][2]["messages"]
            assert DECISION in str(projected) and EARLY in str(projected)
            users = [item for item in projected if item["role"] == "user"]
            assert EARLY not in str(users) and RECENT in str(users)
