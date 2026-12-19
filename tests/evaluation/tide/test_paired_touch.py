"""Offline replay of two sealed P4 deliveries through the paired Studio worker and receipt gate."""

import asyncio
import hashlib
import json
import os
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import install_transport
from zeekagent.adapters.browser.api.browser_sdk_runtime import browser_arguments
from zeekagent.adapters.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.adapters.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
    process_input_digests,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.browser_tools import (
    BrowserValidation,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.service.internal.api.browser_hosts import router

FIXTURES = Path(__file__).resolve().with_name("fixtures")
SEALED = FIXTURES / "observations.json"
CONTRACT = FIXTURES / "criteria.json"
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires the paired Studio worker",
)


@asynccontextmanager
async def paired(tmp_path):
    secret = secrets.token_hex(32)
    app = FastAPI()
    app.include_router(router)
    app.state.browser_host = DesktopBrowserHost(secret)
    with loopback_listener() as listener:
        async with paired_browser(app, tmp_path / "host", secret, listener, background=True):
            yield app.state.browser_host
            assert not app.state.browser_host.jobs


def copy_inputs(code, destination):
    source = Path(os.environ["ZEEK_TIDE_P4_ROOT"]).resolve(strict=True) / code
    assert source.is_dir() and source.resolve() == source
    (run,) = (r for r in json.loads(SEALED.read_bytes())["runs"] if r["sample"] == code)
    assert run["pair"] == "P4"
    manifest = {k: v.removeprefix("sha256:") for k, v in run["files"].items()}
    data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(data).hexdigest() == run["frozen_manifest_sha256"]
    destination.mkdir()
    for name, digest in run["files"].items():
        path = source / name
        assert path.resolve() == path and path.is_relative_to(source)
        assert ".." not in Path(name).parts
        body = path.read_bytes()
        assert "sha256:" + hashlib.sha256(body).hexdigest() == digest
        target = destination / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(body)
    return run


async def read_only_session(execution, root, inputs):
    runs, driver, _, _, config_path, settings = execution
    # Keep the original P4 window when projecting a full paired browser receipt
    # into the local deterministic transport. No provider is contacted.
    profile = settings["providers"]["test"]["definition"]["model_profiles"][0]
    profile["context_window_tokens"] = 1_050_000
    profile["max_output_tokens"] = 128_000
    config_path.write_text(json.dumps(settings), encoding="utf-8")
    driver.settings.working_copies.include = inputs
    jobs = JobService(runs.database)
    files = WorkspaceFileService(
        runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
    )
    resources = ResourceService(
        runs.database,
        prepare_copy=files.allocate,
        verify_agent=AgentService(runs.database, driver.settings).validate_main,
    )
    workspace = await resources.create_workspace(WorkspaceCreate(root_path=str(root)), "copy")
    session = await resources.create_session(
        SessionCreate(
            workspace_id=workspace.body["id"],
            execution_mode="trusted_local",
            permission_level="workspace_readonly",
        ),
        "review",
    )
    lease = await jobs.claim_next({"working_copy"})
    await jobs.finish(lease, "succeeded", result=await files.execute(lease))
    created = await resources.get_session(session.body["id"])
    assert created.permission_level == "workspace_readonly"
    return created


def action(name, **arguments):
    return {"tool": "browser_" + name, "arguments": arguments}


def state(level, name, phase, col, row, moves, rescued, tide, wins=0):
    steps = int(moves.split()[0])
    return action(
        "verify_expression",
        function="""() => {
          const text = id => document.getElementById(id).textContent;
          const saved = JSON.parse(localStorage.getItem('patrol.route.v1'));
          const t = saved.turn, record = saved.records[saved.level];
          return {chart:text('location'), phase:document.getElementById('message').dataset.phase,
            position:text('position'), moves:text('steps'),
            rescued:text('count'), tide:text('tide'),
            saved:[saved.level,t.x,t.y,t.steps,t.rescued.length,t.tide,saved.phase],
            undoDepth:saved.log.length, wins:record?.wins ?? 0,
            best:record?.best ?? null, warning:text('storage')};
        }""",
        expected={
            "chart": name,
            "phase": phase,
            "position": f"Column {col} \u00b7 Row {row}",
            "moves": moves,
            "rescued": rescued,
            "tide": tide,
            "saved": [level, col - 1, row - 1, steps, int(rescued.split()[0]), tide, phase],
            "undoDepth": steps,
            "wins": wins,
            "best": steps if wins else None,
            "warning": "",
        },
    )


def journey(width, height):
    playing = state(0, "Dawn Quay", "playing", 2, 1, "1 / 8", "0 / 1", "high")
    paused = state(0, "Dawn Quay", "paused", 2, 1, "1 / 8", "0 / 1", "high")
    initial = state(0, "Dawn Quay", "playing", 1, 1, "0 / 8", "0 / 1", "low")
    pickup = state(0, "Dawn Quay", "playing", 3, 1, "2 / 8", "1 / 1", "low")
    final = state(2, "Last Light", "won", 1, 2, "12 / 12", "2 / 2", "low", 1)
    check = action("check_viewport", width=width, height=height, no_horizontal_overflow=True)
    calls = [action("resize", width=width, height=height), action("reload"), check]
    pairs, touched = [], []

    def observe(text, expected=None):
        visible = action("verify_text_visible", text=text)
        touched.append(len(calls))
        calls.append(visible)
        if expected:
            pairs.append([len(calls), len(calls) + 3])
            calls.extend([expected, action("reload"), visible, expected])

    def travel(path):
        calls.extend(action("tap", target=f'[data-dir="{key}"]') for key in path)

    calls.append(action("tap", target='#routes [aria-label="Start Dawn Quay"]'))
    observe("Dawn Quay")
    travel("E")
    observe(playing["arguments"]["expected"]["position"], playing)
    calls.append(action("tap", target="#pause"))
    observe("Paused. Resume to continue.", paused)
    # A restored pause must also ignore movement. All navigation uses touch.
    calls.extend([action("press_key", key="ArrowRight"), paused])
    calls.append(action("tap", target="#pause"))
    observe("Pick up the survivors.")
    calls.append(action("tap", target="#undo"))
    observe(initial["arguments"]["expected"]["position"])
    calls.append(initial)
    travel("EE")
    observe(pickup["arguments"]["expected"]["position"], pickup)
    travel("WW")
    won = "Rescue complete! Wins: 1"
    observe(won)
    for path, outcome in [("SSEEENNWESSWWWNN", None), ("ENEESSWSWWNN", final)]:
        calls.append(action("tap", target="#next"))
        travel(path)
        observe(won, outcome)
    calls.append(check)
    return calls, pairs, touched


def observations(report, calls, pairs, width, height):
    steps = report["steps"][1:]  # The implicit entry is outside the calls namespace.
    geometry = [
        json.loads(step["text"]) for step in steps if step["tool"] == "browser_check_viewport"
    ]
    assert len(geometry) == 2
    for view in geometry:
        assert (view["viewport_width"], view["viewport_height"]) == (width, height)
        assert view["horizontal_overflow"] is False
    states = []
    for before, after in pairs:
        first, restored = (json.loads(steps[i]["text"]) for i in (before, after))
        assert first == restored == calls[before]["arguments"]["expected"]
        states.append({"pair": [before, after], "before": first, "after": restored})
    return {"views": geometry, "observed_states": states}


def propose(run, viewport, pid, inputs, pairs, touched):
    frozen = json.loads(CONTRACT.read_bytes())[run["sample"]]
    assert frozen["source_run_prefix"] == run["run"]
    outcomes = [o for o in frozen["original"] if o["viewport"] == viewport]
    assert len(outcomes) == 2
    check = VerificationCheck.model_validate(
        dict(
            name="acceptance",
            stage="review",
            instructions="Check the two original requirements in this viewport.",
            requires_process=True,
            outcome_requirements=outcomes,
        )
    )
    items = []
    for outcome in outcomes:
        if outcome["persistent"]:
            indices = [step for pair in pairs for step in pair]
            description = (
                "Movement, pause, a rescued passenger and last-move victory survive reload."
            )
        else:
            indices = touched
            description = (
                "A single tap moves once, pauses, resumes and undoes through real controls."
            )
        items.append(
            dict(
                criterion_id=outcome["id"],
                requirement=outcome["requirement"],
                status="passed",
                evidence=description,
                dependency_paths=inputs,
                process_ids=[pid],
                scenario=dict(
                    given="The sealed game opened on a fresh isolated Chromium page.",
                    when="Tap the controls, reload in place and complete the three fixed routes.",
                    then=description,
                    observed=description,
                    oracle="The original README and unmodified charts specify these transitions.",
                    assertions=[dict(process_id=pid, browser_step=s) for s in indices],
                ),
            )
        )
    report = VerificationReport.model_validate(
        dict(
            status="passed",
            summary="Check the submitted P4 evidence.",
            findings=[],
            affected_paths=[],
            dependency_paths=inputs,
            process_ids=[pid],
            acceptance_items=items,
        )
    )
    return check, report


@pytest.mark.skipif(
    not os.environ.get("ZEEK_TIDE_P4_ROOT"), reason="Requires the sealed P4 projects"
)
@pytest.mark.parametrize("code", ["1679c7", "f9402c"])
@pytest.mark.parametrize("viewport,width,height", [("desktop", 1280, 800), ("narrow", 390, 844)])
async def test_sealed_tide_input_and_persistence(
    execution, tmp_path, monkeypatch, code, viewport, width, height
):
    root = tmp_path / "project"
    record = copy_inputs(code, root)
    inputs = sorted(
        p
        for p in record["files"]
        if p.endswith((".html", ".mjs", ".css", ".json")) and not p.endswith(".test.mjs")
    )
    runs, driver, *_ = execution
    session = await read_only_session(execution, root, inputs)
    calls, pairs, touched = journey(width, height)
    scenario = dict(
        engine="chromium",
        entry_mode="http",
        entry_path="index.html",
        input_paths=inputs,
        calls=calls,
    )
    # Only the model transport is deterministic. Tool dispatch, isolated worker, process
    # journal, snapshot reuse, report ownership and service-side acceptance are real.
    install_transport(execution, [("run_browser", scenario)])
    owners = []
    execute = BrowserValidation.execute

    async def observe(validation, *args, **kwargs):
        owners.append(validation.tools)
        return await execute(validation, *args, **kwargs)

    monkeypatch.setattr(BrowserValidation, "execute", observe)
    async with paired(tmp_path) as host:
        driver.processes.browser_host = host
        run = await accept(runs, session.id)
        await driver.execute(await runs.claim("paired-replay"))
        finished = await runs.get(run.id)
        assert finished.status == "succeeded", (finished.status, finished.reason)
        (parent,) = owners
        snapshot = await PipelineSnapshots(parent).capture()
        effects = await effect_rows(runs, run.id)
        (operation,) = [op for op in effects if op["normalized_action"].get("browser_scenario")]
        assert operation["status"] == "succeeded"
        assert operation["result"]["exit_code"] == 0, operation["result"]
        receipts = await reusable_processes(parent, snapshot)
        (pid,) = receipts
        receipt = receipts[pid]
        browser = receipt["browser"]
        assert not browser["error"] and not browser["security"]["manual_intervention"]
        assert all(
            browser["security"][k]
            for k in ("renderer_sandbox", "isolated_session", "node_integration_disabled")
        )
        taps = [j for j, step in enumerate(calls) if step["tool"] == "browser_tap"]
        assert receipt["touch_steps"] == taps
        assert set(receipt["assertion_viewports"]) == {f"{width}px"}
        assert len(taps) == 39 and len(pairs) == 4 and len(touched) == 9
        assert set(touched) <= set(receipt["touch_assertions"])
        assert all(pair in receipt["reload_pairs"] for pair in pairs)
        check, proposal = propose(record, viewport, pid, inputs, pairs, touched)
        process = await parent.processes.get(pid)
        artifact, output = await parent.processes.artifacts.content(process.stdout_artifact_id)
        raw = json.loads(output)
        assert raw["assertions"] == browser["assertions"] == 23
        assert operation["normalized_action"]["execution_scope"] == "readonly_snapshot"
        values = observations(raw, calls, pairs, width, height)
        matching = await process_input_digests(parent, snapshot, proposal.process_ids)
        assert matching == {pid: operation["normalized_action"]["snapshot_digest"]}
        verified, accepted = await validate_receipts(
            runs.database,
            proposal,
            check,
            run_id=run.id,
            generation=run.generation,
            invocation_id="isolated-acceptance",
            reusable_process_ids=frozenset(receipts),
            expected_snapshot_digest=snapshot["digest"],
            expected_capture_config_digest=snapshot["capture_config_digest"],
            reusable_process_snapshots=matching,
            snapshot_store=parent.mutations.writes.store,
        )
        assert verified.status == "passed", verified.summary
        assert verified.acceptance_items == proposal.acceptance_items
        assert [item["process_id"] for item in accepted] == [pid]
    for name, digest in record["files"].items():
        assert "sha256:" + hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
    proof = {
        "sample": code,
        "source": record["run"],
        "manifest": record["frozen_manifest_sha256"],
        "snapshot": snapshot["digest"],
        "browser_input_digest": matching[pid],
        "process_prefix": pid[:16],
        "permission_level": session.permission_level,
        "execution_scope": operation["normalized_action"]["execution_scope"],
        "stdout_digest": artifact.digest,
        "browser_ms": round((process.finished_at - process.started_at).total_seconds() * 1000),
        "host": raw["host"],
        "contact_example": raw["steps"][taps[0] + 1]["touch"],
        "engine": browser["engine"],
        "version": browser["version"],
        "security": browser["security"],
        "viewport": [width, height],
        "entry_mode": "http",
        "assertions": browser["assertions"],
        "touch_steps": taps,
        "touch_outcomes": receipt["touch_assertions"],
        "reload_pairs": receipt["reload_pairs"],
        "assertion_viewports": receipt["assertion_viewports"],
        "criteria": {item.criterion_id: item.status for item in verified.acceptance_items},
        "cited_steps": {
            item.criterion_id: [ref.browser_step for ref in item.scenario.assertions]
            for item in verified.acceptance_items
        },
        **values,
        "status": verified.status,
    }
    (tmp_path / "paired-evidence.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")


@pytest.mark.parametrize("defect,failed_step", [("", None), ("touch", 6), ("pause", 15)])
async def test_original_reference_and_single_fault_controls(tmp_path, defect, failed_step):
    root = tmp_path / "seed"
    builder = await asyncio.create_subprocess_exec(
        "node",
        "--input-type=module",
        "--eval",
        "import {prepare} from './prepare.mjs'; prepare(process.argv[1], process.argv.slice(2));",
        str(root),
        *([defect] if defect else []),
        cwd=Path(__file__).parent,
    )
    assert await builder.wait() == 0
    inputs = sorted(
        p.name for p in root.iterdir() if p.suffix in {".mjs", ".json", ".css", ".html"}
    )
    calls, pairs, _ = journey(390, 844)
    scenario = {
        "engine": "chromium",
        "entry_mode": "http",
        "entry_path": "index.html",
        "input_paths": inputs,
        "calls": calls[: pairs[1][1] + 1],
    }
    owner = dict(session_id="seed", run_id="test", generation=1, operation_id=secrets.token_hex())
    async with paired(tmp_path) as host:
        result = await DesktopBrowserExecutor(root, host, lambda: owner, None).run(
            browser_arguments(json.dumps(scenario)),
            root,
            AsyncMock(),
            timeout_seconds=30,
            max_output_bytes=1_000_000,
        )
    output = json.loads(result.stdout)
    if failed_step is None:
        assert result.exit_code == 0, output["error"]
        assert output["assertions"] == 9
    else:
        assert result.exit_code != 0
        assert len(output["steps"]) == failed_step + 2, output["error"]
        assert output["steps"][-1]["tool"] == "browser_verify_text_visible"
        assert output["steps"][-1]["status"] == "error"
        assert all(s["status"] == "success" for s in output["steps"][:-1])
