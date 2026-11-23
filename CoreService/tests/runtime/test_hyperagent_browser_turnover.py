"""Measure repeated native verifications without restarting Studio or renewing its pairing."""

import json
import os
import sys
from statistics import median
from time import perf_counter

import pytest

from tests.integrations.test_electron_browser_preparation import browser_workspace
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_BROWSER_TURNOVER") != "1",
    reason="Explicit comparison of 64 real Chromium executions on Windows",
)


async def test_native_partition_turnover_releases_resources_without_replacing_studio_or_its_pairing(
    tmp_path,
):
    results = {}
    calls = [
        {
            "tool": "browser_verify_expression",
            "arguments": {"function": "() => localStorage.saved === undefined"},
        },
        {"tool": "browser_click", "arguments": {"target": "button"}},
        {"tool": "browser_reload", "arguments": {}},
        {
            "tool": "browser_verify_expression",
            "arguments": {"function": "() => localStorage.saved === 'packed'"},
        },
    ]
    for mode in ("in_process", "isolated"):
        root = tmp_path / mode
        root.mkdir()
        samples, elapsed = {}, []
        async with (
            BrowserReplayGroup() as group,
            browser_workspace(
                root,
                resource_group=group,
                isolated_pages=mode == "isolated",
                observe_resources=False,
            ) as (host, verify, _, journal),
        ):
            (root / "snapshot/index.html").write_text(
                "<button onclick=\"localStorage.saved='packed'\">Pack</button>"
            )
            epoch = host.epoch
            for index in range(1, 33):
                start = perf_counter()
                result = await verify(("packing", "catalog")[index % 2], calls=calls)
                elapsed.append((perf_counter() - start) * 1000)
                report = json.loads(result.stdout)
                assert result.exit_code == 0 and report["assertions"] == 2, (
                    mode,
                    index,
                    report.get("error"),
                    [step["text"] for step in report["steps"]],
                )
                assert host.epoch == epoch and not host.jobs
                if index % 8 == 0:
                    samples[index] = await group.memory()
            assert sum(row["kind"] == "done" for row in journal) == 32
        results[mode] = {
            "samples": samples,
            "median_ms": round(median(elapsed), 1),
            "assertions": 64,
        }
    (tmp_path / "turnover.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results), flush=True)
    for process in ("browser_host", "browser_tree"):
        previous = results["in_process"]["samples"]
        isolated = results["isolated"]["samples"]
        before = previous[32][process]["HandleCount"] - previous[8][process]["HandleCount"]
        after = isolated[32][process]["HandleCount"] - isolated[8][process]["HandleCount"]
        assert after < before, (process, before, after)
