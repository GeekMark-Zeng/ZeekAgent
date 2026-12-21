"""Create a cold current-26 profile through the real app, with an answered native interrupt."""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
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
from zeekagent.service.bootstrap import create_app

NOTE = "First committed attachment.\n" * 128
ANSWER = "Keep the note as it is."


async def capture(root: Path, *, answer: bool = True) -> Path:
    profile = root / "profile"
    profile.mkdir()
    project = root / "project"
    definition = binding("openai_chat").provider.model_dump(mode="json")
    model = definition["model_profiles"][0]
    model["context_window_tokens"] = 32768 + model["max_output_tokens"]
    configuration = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    (profile / "config.yaml").write_text(json.dumps(configuration), encoding="utf-8")
    probe = ProviderProbe()
    probe.outputs = [
        tool_stream([("write_file", {"path": "note.txt", "content": NOTE})]),
        tool_stream([("ask_user", {"prompt": "Keep the note?"})]).replace("call_0", "call_1"),
    ]
    app = create_app(
        AppSettings(data_dir=profile), model_transport=httpx2.MockTransport(probe.handle)
    )
    with patch.dict(os.environ, {"ZEEK_USER_HOME": str(root / "home")}):
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
            ) as client,
        ):
            session = (await writer_session(client, project, "author")).json()
            response = await create_turn(
                client, session["id"], "note", text="Write a note and ask whether to keep it."
            )
            assert response.status_code == 202
            run = await wait_status(
                client,
                response.json()["run_id"],
                {"waiting_input", "failed", "succeeded", "recovery_required"},
            )
            assert run["status"] == "waiting_input", (run["status"], run.get("reason"))
            assert (project / "note.txt").read_text("utf-8") == NOTE
            # Simulate shutdown with an admitted input that no worker has claimed yet.
            if answer:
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
    return await asyncio.to_thread(stopped_copy, profile / "zeek.db")


def stopped_copy(source: Path) -> Path:
    assert not Path(str(source) + "-wal").exists()
    copy = source.parent.parent / "stopped.db"
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as reader,
        closing(sqlite3.connect(copy)) as writer,
    ):
        reader.backup(writer)
    return copy


def export_case(directory: Path) -> None:
    from tooling.migration.checkpoint_archive import export_checkpoints

    directory.mkdir()
    db_path = asyncio.run(capture(directory))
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
