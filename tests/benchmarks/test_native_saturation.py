"""Run the original two-board workload through the standalone HTTP service.

Only translate fixture messages to the current model protocol. All project
setup, scheduling barriers, acceptance and deadline assertions are shared.
"""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from tests.api.test_hyperagent_capacity import capacity
from tests.api.test_hyperagent_dispatch import allow_dispatch
from tests.benchmarks.native_service import initialize, memory, sample, service, watch_tree
from tests.benchmarks.test_hyperagent_saturation import (
    SLOTS,
    PairedRelease,
    claim_latencies,
    observe,
)
from tests.compatibility.native_service import BIN, ROOT, local_model
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream


class Loopback:
    def __init__(self, fixture):
        self.fixture = fixture
        self.loop = asyncio.get_running_loop()
        self.count = 0

    def __call__(self, method, path, body):
        assert method == "POST" and path == "/v1/chat/completions"
        request = asyncio.run_coroutine_threadsafe(self.respond(body), self.loop)
        return request.result(120)

    async def respond(self, body):
        self.count += 1
        step = self.count
        prompt = json.dumps(body["messages"])
        names = {t["function"]["name"] for t in body.get("tools", [])}
        if "Propose the outcomes" in prompt:
            data = json_stream(self.fixture.plan(prompt))
        elif "resolve_task_scope" in names:
            # The scope resolver accepts only a typed action. No additional
            # write scope or tool permission is granted by this read workload.
            data = tool_stream(
                [
                    (
                        "resolve_task_scope",
                        dict(
                            action="keep",
                            evidence="",
                            write_scope=None,
                            release_ids=[],
                            question="",
                        ),
                    )
                ]
            )
        else:
            data = await self.fixture.respond(body)
        if not isinstance(data, str):
            return (
                data.status_code,
                data.content,
                "application/json",
                {key: value for key, value in data.headers.items() if key.lower() == "retry-after"},
            )
        lines = []
        for line in data.splitlines(keepends=True):
            if '"tool_calls": [' in line:
                delta = json.loads(line[6:])
                for call in delta["choices"][0]["delta"]["tool_calls"]:
                    call["id"] = f"replay-{step}-{call['index']}"
                    fn = call["function"]
                    if fn["name"] == "submit_verification":
                        # Executor selection now belongs to the service. Submit
                        # the unchanged assertion, dependencies and evidence.
                        wrapper = json.loads(fn["arguments"])
                        assert wrapper["executor"] == "main"
                        fn["arguments"] = json.dumps(wrapper["report"])
                line = "data: " + json.dumps(delta) + "\n"
            lines.append(line)
        return 200, "".join(lines).encode(), "text/event-stream"


def diagnose(db):
    for statement in (
        "select kind,status,count(*) from zeek_jobs group by kind,status",
        "select state,json_extract(detail_json,'$.dispatch_reason'),count(*) "
        "from zeek_hyper_work_items group by 1,2",
        "select status,json_extract(snapshot_json,'$.reason'),count(*) from zeek_runs group by 1,2",
        "select json_extract(document_json,'$.status'),"
        "json_extract(document_json,'$.checkpoint.issues'),count(*) "
        "from zeek_verification_reviews group by 1,2",
        "select kind,status,count(*) from zeek_attempts group by 1,2",
    ):
        print(json.dumps(db.execute(statement).fetchall()), flush=True)


async def exercise(root: Path):
    pair = PairedRelease(root / "projects")
    fixture = Loopback(pair)
    profile = root / "service"
    peaks = {}
    with local_model(fixture) as (endpoint, calls):
        await asyncio.to_thread(initialize, profile, endpoint, SLOTS)
        async with service(profile, root / "host") as (proc, client, group):
            for board in pair.boards.values():
                await board.register(client)
                board.start(False)
            epoch = await allow_dispatch(client, SLOTS)
            assert (await capacity(client))["available"] == SLOTS
            target = (profile / "native.sqlite3").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(target, uri=True)) as db:
                start = sample(proc)
                running = asyncio.create_task(watch_tree(proc, group, peaks))
                try:
                    result = await observe(pair, client, db, epoch)
                except BaseException:
                    diagnose(db)
                    raise
                finally:
                    running.cancel()
                    await asyncio.gather(running, return_exceptions=True)
                end = sample(proc)
                result.update(end["writes"])
                result["claims"] = claim_latencies(db)
                result["model_requests"] = len(calls)
                assert result["model_requests"] == fixture.count == 142
                result["service_mib"] = memory(proc.pid)
                result["service_and_browser_peak_mib"] = peaks
                assert peaks["samples"] > 0
                result["start"] = start["memory"]
                result["end"] = end["memory"]
                result["runtime"] = (BIN / "zeekagent-server.exe").name
            # Measure after the task receipts are released, with no second request.
            await asyncio.sleep(0.3)
            result["released_mib"] = memory(proc.pid)
            assert len(calls) == 142
        with closing(sqlite3.connect(target, uri=True)) as db:
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert not db.execute("pragma foreign_key_check").fetchall()
    result["desktop"] = json.loads((root / "host" / "cleanup.json").read_bytes())["metrics"]
    assert result["desktop"]["samples"] > 0
    print(json.dumps(result), flush=True)


@pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("ZEEK_NATIVE_SATURATION") != "1",
    reason="Opt-in Windows release and browser worker benchmark",
)
def test_native_paired_release(tmp_path):
    subprocess.run(
        [sys.executable, "-m", "tests.benchmarks.test_native_saturation", str(tmp_path)],
        cwd=ROOT,
        check=True,
        timeout=200,
        env={**os.environ, "ZEEK_RELEASE": "1"},
    )


if __name__ == "__main__":
    asyncio.run(exercise(Path(sys.argv[1])))
