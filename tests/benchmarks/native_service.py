"""Bounded, local-only process fixtures for the release service and Studio.

A new profile uses the public configuration API. The measured service is a
fresh process, with its production run queue and browser worker.
"""

import asyncio
import json
import os
import secrets
import subprocess
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from time import perf_counter

import httpx

from tests.compatibility.native_service import API, BIN, PACKAGED, ROOT, native_client, provider
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup


def runtime_identity(*, build=ROOT, release=None):
    """Compare every registered byte to the source tree before and after measurement."""
    if release is None and not PACKAGED:
        raise RuntimeError("Select the installed release with ZEEK_TEST_PACKAGED=1.")
    args = ["node", str(ROOT / "evals/runners/runtime.mjs"), "--build", str(build)]
    if release is not None:
        args.extend(("--release", str(release)))
    result = subprocess.run(
        args,
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[:2048])
    receipt = json.loads(result.stdout)
    assert len(receipt["receiptHash"]) == len(receipt["sourceHash"]) == 64
    return receipt


def initialize(directory: Path, endpoint: str, slots: int):
    with native_client(directory) as client:
        provider(client, endpoint, tools=True)
        previous = client.get(API + "/service/settings").raise_for_status()
        assert previous.json()["limits"]["concurrent_model_requests"] == 10
        value = client.patch(
            API + "/service/settings",
            headers={"If-Match": previous.headers["etag"], "Idempotency-Key": "select-loopback"},
            json={"default_model_ref": "controlled/fixture", "limits": {"concurrent_runs": slots}},
        )
        assert value.status_code == 200, value.text


@contextmanager
def launched(directory: Path):
    token = secrets.token_hex(16)
    private = secrets.token_hex(32)
    with subprocess.Popen(
        [
            BIN / "zeekagent-server.exe",
            "--data-dir",
            directory,
            "--port",
            "0",
            "--nonce",
            token,
            "--measure",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        text=True,
        encoding="utf-8",
    ) as proc:
        try:
            proc.stdin.write("browser_pair " + private + "\n")
            proc.stdin.flush()
            prefix, raw = proc.stdout.readline(4096).split(" ", 1)
            assert prefix == "STUDIO_CORE_READY"
            detail = json.loads(raw)
            assert detail["nonce"] == token and detail["pid"] == proc.pid
            url = detail["endpoint"]
            assert url.startswith("http://127.0.0.1:")
            yield proc, private, url
        finally:
            if proc.poll() is None:
                try:
                    proc.stdin.write("shutdown\n")
                    proc.stdin.flush()
                    assert proc.wait(10) == 0
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(5)


def sample(proc):
    proc.stdin.write("sample\n")
    proc.stdin.flush()
    tag, body = proc.stdout.readline(4096).split(" ", 1)
    assert tag == "STUDIO_CORE_SAMPLE"
    report = json.loads(body)
    assert report["writes"].pop("dropped") == 0
    assert report["memory"]["heap"]["default_committed"] > 0
    return report


def memory(pid):
    import pywintypes
    import win32api
    import win32con
    import win32process

    try:
        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid
        )
        try:
            info = win32process.GetProcessMemoryInfo(handle)
            return {
                k: round(info[k] / 2**20, 2)
                for k in (
                    "WorkingSetSize",
                    "PeakWorkingSetSize",
                    "PagefileUsage",
                    "PeakPagefileUsage",
                )
            }
        finally:
            handle.Close()
    except pywintypes.error:
        return {}


@asynccontextmanager
async def tree_memory(service_pid, group):
    """Sample both runtimes' service and complete browser job at the same instants."""
    peaks = {"samples": 0, "max_gap_ms": 0}

    async def watch():
        last = perf_counter()
        while True:
            service = memory(service_pid)
            if not service:
                raise RuntimeError("The measured service exited.")
            members = group.members()
            if service_pid in members:
                raise RuntimeError("The service would be counted twice.")
            pages = list(map(memory, members))
            if group.pid in members and all(pages) and members == group.members():
                now = perf_counter()
                peaks["max_gap_ms"] = max(peaks["max_gap_ms"], round((now - last) * 1000, 2))
                last = now
                for field in ("WorkingSetSize", "PagefileUsage"):
                    total = round(sum(page[field] for page in pages) + service[field], 2)
                    peaks[field] = max(total, peaks.get(field, 0))
                peaks["samples"] += 1
            await asyncio.sleep(0.05)

    watcher = asyncio.create_task(watch())
    try:
        yield peaks
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher
    assert peaks["samples"] > 0


async def compile_host(helper: Path):
    command = await asyncio.create_subprocess_exec(
        str(ROOT / "node_modules/@esbuild/win32-x64/esbuild.exe"),
        "tests/client/helpers/browser-host-entry.ts",
        "--bundle",
        "--platform=node",
        "--format=cjs",
        "--external:electron",
        f"--outfile={helper}",
        cwd=ROOT,
    )
    assert await command.wait() == 0


@asynccontextmanager
async def paired(directory, secret, url, *, observe=False):
    directory.mkdir()
    (directory / "endpoint.json").write_text(json.dumps(int(url.split(":")[-1])), encoding="utf-8")
    helper = directory / "browser.cjs"
    await compile_host(helper)
    env = dict(os.environ)
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.pop("NODE_OPTIONS", None)
    env.pop("NODE_PATH", None)
    env["ZEEK_TEST_NATIVE_BROWSER"] = str(BIN)
    env["ZEEK_HYPER_SATURATION"] = "1"
    command = [
        str(ROOT / "node_modules/electron/dist/electron.exe"),
        str(helper),
        str(directory),
        str(BIN / "browser_sdk" if PACKAGED else ROOT / "resources/browser_sdk"),
        "--background-replay",
        "--isolated-pages",
    ]
    if observe:
        command.append("--observe-resources")
    async with BrowserReplayGroup() as group:
        group.launch(command, env, stdin=secret.encode("ascii"))
        try:
            async with asyncio.timeout(15):
                while not (directory / "browser-ready").exists():
                    assert group.returncode is None, (directory / "app-error.txt").read_text()
                    await asyncio.sleep(0.04)
            yield group
        finally:
            (directory / "result.json").write_text("[]")
            try:
                assert await asyncio.wait_for(group.wait(), 12) == 0
            except TimeoutError:
                group.terminate()
                await group.wait()
                raise
    cleanup = json.loads((directory / "cleanup.json").read_bytes())
    assert not cleanup["remaining"] and cleanup["studioAlive"]


@asynccontextmanager
async def service(directory: Path, host: Path, *, observe=False):
    with launched(directory) as (proc, secret, url):
        async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=8) as client:
            async with paired(host, secret, url, observe=observe) as group:
                yield proc, client, group
