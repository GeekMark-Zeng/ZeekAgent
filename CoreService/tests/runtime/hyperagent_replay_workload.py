"""A native ten-workspace replay with a slow page and a repeatable model fault."""

import asyncio
import json
from collections import Counter

import httpx2

from tests.api.test_hyperagent_browser_delivery import formal_report
from tests.api.test_hyperagent_dispatch import register
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream

PAGE = """<!doctype html><html lang="en"><title>Release check</title>
<button id="check">Check release</button><output></output>
<script>document.querySelector('button').onclick = () => setTimeout(() => {
  document.querySelector('output').textContent = 'Release ready';
}, 800);</script></html>"""


class ReleaseReplay:
    def __init__(self, root, *, count=10, label=None):
        prefix = label or "Board"
        release = f"{label} release" if label else "release"
        self.paths = [root / f"{prefix}-{i:02d}" / "project" for i in range(count)]
        self.plans = [
            {"outcome": f"Inspect {release} batch {i:02d}", "workspace_reference": str(path)}
            for i, path in enumerate(self.paths)
        ]
        self.quotes = [
            f'Check the {release} page in "{path}".'
            if i == 0
            else f'Inspect the {release} note in "{path}".'
            for i, path in enumerate(self.paths)
        ]
        self.owners = [
            dict(input_revision=1, quote=quote, owner_index=i, participant_indices=[i])
            for i, quote in enumerate(self.quotes)
        ]
        self.steps = Counter()
        self.limited = False
        self.rate_limits = 0
        self.browser_process = None
        self.inflight = self.peak = 0

    async def register(self, client):
        for i, path in enumerate(self.paths):
            await register(client, path, path.parent.name)
            if i == 0:
                (path / "index.html").write_text(PAGE, encoding="utf-8")
            else:
                (path / "release.txt").write_text(f"Release {i:02d} accepted.", encoding="utf-8")

    def start(self, rate_limit):
        assert not self.inflight
        self.steps.clear()
        self.browser_process = None
        self.limited = rate_limit
        self.peak = 0

    async def respond(self, body):
        messages = body["messages"]
        prompt = json.dumps(messages)
        (i,) = [index for index, plan in enumerate(self.plans) if plan["outcome"] in prompt]
        if i == 1 and self.limited:
            self.limited = False
            self.rate_limits += 1
            return httpx2.Response(
                429, headers={"Retry-After": "1"}, json={"error": {"message": "Replay rate limit"}}
            )
        self.steps[i] += 1
        step = self.steps[i]
        if step == 1:
            self.inflight += 1
            self.peak = max(self.peak, self.inflight)
            try:
                await asyncio.sleep(0.25)
            finally:
                self.inflight -= 1
            if i:
                return tool_stream([("read_file", {"path": "release.txt"})])
            return tool_stream(
                [
                    (
                        "run_browser",
                        {
                            "entry_path": "index.html",
                            "input_paths": ["index.html"],
                            "calls": [
                                {"tool": "browser_click", "arguments": {"target": "#check"}},
                                {
                                    "tool": "browser_verify_text_visible",
                                    "arguments": {"text": "Release ready"},
                                    "requirement": self.quotes[i],
                                },
                            ],
                        },
                    )
                ]
            )
        if step == 2:
            if i:
                proof = submission(paths=["release.txt"])
                proof["report"]["acceptance_items"][0].update(
                    requirement=self.quotes[i], evidence_kind="inspection"
                )
            else:
                content = next(m["content"] for m in reversed(messages) if m["role"] == "tool")
                if isinstance(content, list):
                    content = next(
                        block["text"] for block in content if block.get("type") == "text"
                    )
                receipt, _ = json.JSONDecoder().raw_decode(content)
                assert receipt.get("exit_code") == 0, receipt
                self.browser_process = receipt["process_id"]
                proof = formal_report(["index.html"], {self.quotes[i]: self.browser_process})
            return tool_stream([("submit_verification", proof)])
        return chat_stream()
