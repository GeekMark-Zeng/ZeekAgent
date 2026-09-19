"""Opt-in HTTP evaluation without changing service permissions or model configuration."""

import asyncio
import ipaddress
import json
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from zeekagent.evaluation import SUITE_VERSION
from zeekagent.evaluation.cases import CASES, Case
from zeekagent.evaluation.grading import expected_inventory, grade, inventory

TERMINAL = {"succeeded", "failed", "cancelled"}
BLOCKED = {"waiting_approval", "waiting_input", "paused", "recovery_required"}


def local_url(value: str) -> str:
    parts = urlsplit(value)
    try:
        loopback = (
            parts.hostname == "localhost" or ipaddress.ip_address(parts.hostname or "").is_loopback
        )
    except ValueError:
        loopback = False
    if (
        parts.scheme not in {"http", "https"}
        or not loopback
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in {"", "/"}
    ):
        raise ValueError("Use a loopback service origin without credentials, path or query")
    return value.rstrip("/")


class Runner:
    def __init__(self, client: httpx.AsyncClient, model_ref: str, timeout: float = 600) -> None:
        local_url(str(client.base_url))
        if not model_ref.strip() or not 0 < timeout <= 3600:
            raise ValueError("A model reference and timeout in (0, 3600] are required")
        self.client = client
        self.model_ref = model_ref
        self.timeout = timeout

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        version: int | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Idempotency-Key": key or str(uuid.uuid4())} if method == "POST" else {}
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        response = await self.client.request(method, path, json=body, headers=headers)
        response.raise_for_status()
        result: dict[str, Any] = response.json()
        return result

    async def cancel(self, run_id: str) -> str:
        try:
            async with asyncio.timeout(15):
                run = await self.request("GET", f"/api/v1/runs/{run_id}")
                if run["status"] in TERMINAL:
                    return str(run["status"])
                await self.request(
                    "POST",
                    f"/api/v1/runs/{run_id}/cancel",
                    {
                        "expected_version": run["version"],
                        "expected_generation": run["generation"],
                        "reason": "Evaluation stopped at a blocked state or timeout.",
                    },
                    version=run["version"],
                )
                while True:
                    run = await self.request("GET", f"/api/v1/runs/{run_id}")
                    if run["status"] in TERMINAL:
                        return str(run["status"])
                    await asyncio.sleep(0.1)
        except (TimeoutError, httpx.HTTPError, KeyError, ValueError):
            return "unconfirmed"

    async def attempts(self, run_id: str) -> list[dict[str, Any]]:
        path = f"/api/v1/runs/{run_id}/attempts"
        params: dict[str, str | int] = {"limit": 200}
        seen: set[str] = set()
        result: dict[str, dict[str, Any]] = {}
        for _ in range(100):
            response = await self.client.get(path, params=params)
            response.raise_for_status()
            page = response.json()
            for item in page["items"]:
                result[item["id"]] = item
            cursor = page.get("next_cursor")
            if not cursor:
                return list(result.values())
            if cursor in seen:
                raise ValueError("Repeated attempt pagination cursor")
            seen.add(cursor)
            params.update(cursor=cursor, snapshot_cursor=page["snapshot_cursor"])
        raise ValueError("Attempt collection exceeds evaluation limit")

    async def run_case(self, case: Case, original: Path, repeat: int) -> dict[str, Any]:
        await asyncio.to_thread(case.materialize, original)
        original = await asyncio.to_thread(original.resolve)
        result: dict[str, Any] = {
            "case": case.id,
            "repeat": repeat,
            "passed": False,
            "status": "error",
            "usage": None,
        }
        started = time.monotonic()
        run_id: str | None = None
        settled = False
        try:
            async with asyncio.timeout(self.timeout):
                workspace = await self.request(
                    "POST",
                    "/api/v1/workspaces",
                    {
                        "root_path": str(original),
                        "name": f"Eval {case.id} {repeat}",
                    },
                )
                result["workspace_id"] = workspace["id"]
                if await asyncio.to_thread(inventory, original) != expected_inventory(case):
                    result["status"] = "invalid_fixture"
                    raise ValueError("The source fixture changed before session creation")
                result["session_request_key"] = str(uuid.uuid4())
                result["status"] = "dispatch_unconfirmed"
                started_session = await self.request(
                    "POST",
                    "/api/v1/sessions",
                    {
                        "workspace_id": workspace["id"],
                        "execution_mode": "trusted_local",
                        "mode": "build",
                        "model_ref": self.model_ref,
                        "input": {"content_blocks": [{"type": "text", "text": case.prompt}]},
                    },
                    key=result["session_request_key"],
                )
                session = started_session["session"]
                run_id = str(started_session["run"]["run_id"])
                result["run_id"] = run_id
                result["title_usage"] = started_session["title_usage"]
                result["title_job_id"] = started_session.get("title_job_id")
                result["session_id"] = session["id"]
                while True:
                    session = await self.request("GET", f"/api/v1/sessions/{session['id']}")
                    if session.get("working_copy_id"):
                        copy = await self.request(
                            "GET", f"/api/v1/working-copies/{session['working_copy_id']}"
                        )
                        if copy["status"] == "ready":
                            break
                        if copy["status"] in {"failed", "unavailable"}:
                            raise ValueError("Execution directory preparation failed")
                    await asyncio.sleep(0.1)
                if copy["session_id"] != session["id"] or copy["workspace_id"] != workspace["id"]:
                    raise ValueError("Execution directory ownership mismatch")
                root = await asyncio.to_thread(Path(copy["root_path"]).resolve, strict=True)
                direct = copy.get("storage_mode") == "workspace"
                if direct:
                    if root != original:
                        raise ValueError("The direct workspace must match the evaluation fixture")
                elif root == original or root.is_relative_to(original):
                    raise ValueError("Historical evaluation requires an independent directory")
                result["storage_mode"] = "workspace" if direct else "managed"
                result["status"] = "running"
                while True:
                    run = await self.request("GET", f"/api/v1/runs/{run_id}")
                    if run["status"] in TERMINAL | BLOCKED:
                        break
                    await asyncio.sleep(0.1)
                result.update(
                    status=run["status"],
                    usage=run.get("usage"),
                    config_digest=run.get("config_digest"),
                )
                settled = run["status"] in TERMINAL
                if not settled:
                    result["cleanup"] = await self.cancel(run_id)
                    settled = result["cleanup"] in TERMINAL
                    return result
                attempts = await self.attempts(run_id)
                result["model_calls"] = sum(item["kind"] == "model" for item in attempts)
                result["tool_calls"] = sum(item["kind"] == "tool" for item in attempts)
                result["observed_models"] = sorted(
                    {item["model_ref"] for item in attempts if item.get("model_ref")}
                )
                response = await self.client.get(f"/api/v1/sessions/{session['id']}/context")
                if response.status_code != 404:
                    response.raise_for_status()
                    context = response.json()
                    result["context"] = {
                        key: context.get(key)
                        for key in (
                            "model_ref",
                            "reasoning_effort",
                            "context_window_tokens",
                            "max_input_tokens",
                            "max_output_tokens",
                            "diagnostics",
                            "skill_names",
                        )
                    }
                if run["status"] == "succeeded":
                    result["grading"] = await grade(case, root, original, direct_workspace=direct)
                    result["passed"] = result["grading"]["passed"] and (
                        case.id != "greeting" or result["tool_calls"] == 0
                    )
        except (TimeoutError, httpx.HTTPError, OSError, ValueError, KeyError) as error:
            # Avoid copying HTTP response bodies, credentials or model text into errors.
            result["error"] = type(error).__name__
        finally:
            if run_id and not settled:
                result["cleanup"] = await self.cancel(run_id)
            result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        return result


async def run_suite(
    runner: Runner, root: Path, cases: list[str], repeats: int, label: str, conditions: str
) -> dict[str, Any]:
    if not cases or len(set(cases)) != len(cases) or any(name not in CASES for name in cases):
        raise ValueError("Choose distinct known cases")
    if not 1 <= repeats <= 20 or not conditions.strip():
        raise ValueError("Use 1..20 repeats and describe the model/configuration conditions")
    await asyncio.to_thread(root.mkdir, parents=True, exist_ok=False)
    report: dict[str, Any] = {
        "suite": SUITE_VERSION,
        "label": label,
        "model_ref": runner.model_ref,
        "conditions": conditions,
        "cases": cases,
        "repeats": repeats,
        "results": [],
        "evaluation_mode": "trusted_local",
        "real_model_quality_claim": False,
    }
    health = await runner.request("GET", "/api/v1/health")
    report["service_version"] = health.get("service_version")
    for repeat in range(1, repeats + 1):
        for name in cases:
            result = await runner.run_case(CASES[name], root / f"{name}-{repeat}", repeat)
            report["results"].append(result)
            # Keep recoverable progress even if the CLI is interrupted before its final output.
            await asyncio.to_thread(save_progress, root, report)
    return report


def save_progress(root: Path, report: dict[str, Any]) -> None:
    temporary = root / "progress.json.tmp"
    temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temporary.replace(root / "progress.json")
