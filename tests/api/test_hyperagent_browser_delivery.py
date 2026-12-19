"""Run both workspace agents, their versioned handoff and the real paired Chromium host."""

import asyncio
import json
import os
import secrets
import sys

import pytest
from sqlalchemy import func, select, update

from tests.api.hyperagent_paired_browser import browser_listener as browser_listener
from tests.api.hyperagent_paired_browser import paired_browser
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    mandates,
    notifications,
)
from zeekagent.adapters.storage.internal.persistence.tables import events

JOINT = "Save a record through the actual service and reopen it from the page."
SERVICE = """import json
records = {"neighbor": {"id": "neighbor", "name": "Dock ledger 73"}}
def application(environ, start_response):
    identifier = environ["PATH_INFO"].split("/")[-1]
    if environ["REQUEST_METHOD"] == "POST":
        records["7"] = json.load(environ["wsgi.input"])
        status, data = "201 Created", {"record_id": "7"}
    elif identifier in records:
        status, data = "200 OK", records[identifier]
    else:
        status, data = "404 Not Found", {}
    start_response(status, [("Content-Type", "application/json")])
    return [json.dumps(data).encode()]
"""
API_CHECK = """import io, json
from ledger import application
def call(method, path, value=None):
    env = {"PATH_INFO": path, "REQUEST_METHOD": method,
           "wsgi.input": io.BytesIO(json.dumps(value).encode())}
    return json.loads(b"".join(application(env, lambda status, headers: None)))
saved = call("POST", "/records", {"name": "dock"})
assert call("GET", "/records/" + saved["record_id"])["name"] == "dock"
"""
PAGE = """<!doctype html><meta charset="utf-8"><title>Ledger</title>
<button id="save">Save record</button><button id="reopen">Reopen record</button><p id="result"></p>
<script src="adapter.js"></script><script>
const output = document.querySelector('#result');
document.querySelector('#save').onclick = async () => {
  const response = await fetch('/api/records', {
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name:'Dock ledger 73'})});
  sessionStorage.record = recordNumber(await response.json());
  output.textContent = 'Saved';
};
document.querySelector('#reopen').onclick = async () => {
  const response = await fetch('/api/records/' + sessionStorage.record);
  output.textContent = (await response.json()).name || 'Record unavailable';
};
</script>"""
WRONG = "globalThis.recordNumber = record => record.id;\n"
NEIGHBOR = "globalThis.recordNumber = record => record.id ?? 'neighbor';\n"
FIXED = "globalThis.recordNumber = record => record.record_id ?? record.id;\n"
WEB_CHECK = """require('./adapter.js');
require('node:assert/strict').equal(globalThis.recordNumber({id:'7'}), '7');
"""


def scenario(grant, inputs):
    return {
        "entry_mode": "http",
        "entry_path": "index.html",
        "input_paths": inputs,
        "service": {"handoff_id": grant, "entry_path": "service.py", "mount": "/api"},
        "calls": [
            {"tool": "browser_click", "arguments": {"target": "#save"}},
            {"tool": "browser_verify_text_visible", "arguments": {"text": "Saved"}},
            {"tool": "browser_reload", "arguments": {}},
            {"tool": "browser_click", "arguments": {"target": "#reopen"}},
            {
                "tool": "browser_verify_text_visible",
                "arguments": {"text": "Dock ledger 73"},
                "requirement": JOINT,
            },
            {
                "tool": "browser_take_screenshot",
                "arguments": {"type": "png", "filename": "reopened.png"},
            },
        ],
    }


def check(program, argv, paths, mode):
    return tool_stream(
        [
            (
                "run" if mode == "sim" else "run_validation",
                {"program": program, "argv": argv, "input_paths": paths},
            )
        ]
    )


def formal_report(paths, evidence):
    receipt = submission(paths=paths, scope="localized", process_ids=list(evidence.values()))
    receipt["report"]["acceptance_items"] = [
        {
            "requirement": text,
            "evidence": "Observed through the declared native entry point.",
            "status": "passed",
            "dependency_paths": paths,
            "process_ids": [process],
        }
        for text, process in evidence.items()
    ]
    return receipt


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires the installed Electron host and native Windows validation",
)
@pytest.mark.parametrize(
    ("wrong_record", "initial_owner", "mode"),
    [
        (False, "page", None),
        (True, "page", None),
        (True, "unassigned", None),
        (True, "service", None),
        (True, "page", "sim"),
    ],
    ids=["missing-record", "same-name", "assign-missing-owner", "transfer-from-service", "sim"],
)
async def test_adopted_service_and_page_fail_then_deliver_the_repaired_combination(
    tmp_path, browser_listener, wrong_record, initial_owner, mode
):
    needs_decision = initial_owner != "page"
    source, web = tmp_path / "producer" / "api", tmp_path / "recipient" / "web"
    local_api = f'Run the local service check in "{source}".'
    local_web = f'Run the local page check in "{web}".'
    proposals = [
        {"outcome": "Publish the WSGI ledger", "workspace_reference": str(source)},
        {"outcome": "Integrate the ledger page", "workspace_reference": str(web)},
    ]
    claims = [
        dict(input_revision=1, quote=text, owner_index=owner, participant_indices=participants)
        for text, owner, participants in [
            (local_api, 0, [0]),
            (local_web, 1, [1]),
            (JOINT, 0 if initial_owner == "service" else 1, [0, 1]),
        ]
        if text != JOINT or initial_owner != "unassigned"
    ]
    api_paths = ["ledger.py", "api_check.py"]
    web_paths = ["adapter.js", "index.html", "page-check.cjs", "service.py"]
    stage = [0, 0]
    results = {}
    fixture_errors = []
    first_attempt, continue_repair = asyncio.Event(), asyncio.Event()
    needs_owner, local_delivery_checked = asyncio.Event(), asyncio.Event()
    verifying_assignment = False
    grant = ""

    async def reply(body):
        nonlocal grant, verifying_assignment
        prompt = str(body["messages"])
        if "Analyze the workspace reports" in prompt:
            needs_owner.set()
            await local_delivery_checked.wait()
            data = json.loads("{" + body["messages"][-1]["content"].split("\n{", 1)[1])
            options = data["assignment_options"]
            gap = next(r for r in options["outcomes"] if r["text"] == JOINT)
            if initial_owner == "service":
                service = next(
                    t for t in options["work_items"] if t["outcome"] == proposals[0]["outcome"]
                )
                assert gap["current_owner_task_id"] == service["task_id"]
            owner = next(
                t["task_id"]
                for t in options["work_items"]
                if t["outcome"] == proposals[1]["outcome"]
            )
            return json_stream(
                {
                    "summary": "The page team will verify the shared outcome.",
                    "next_steps": [],
                    "source_numbers": data["required_sources"],
                    "assignments": [
                        {
                            "source_number": data["required_sources"][0],
                            "requirement_id": gap["id"],
                            "owner_task_id": owner,
                            "participant_task_ids": [t["task_id"] for t in options["work_items"]],
                        }
                    ],
                }
            )
        if schema_name(body) == "VerificationReport":
            in_web = "repaired" in results or "first_local_page" in results
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream(
                    [("read_file", {"path": "adapter.js" if in_web else "ledger.py"})]
                )
            proof = (
                {
                    local_web: results["local_after"]["process_id"],
                    JOINT: results["repaired"]["process_id"],
                }
                if "repaired" in results
                else {local_web: results["first_local_page"]["process_id"]}
                if in_web
                else {local_api: results["api"]["process_id"]}
            )
            return json_stream(formal_report(web_paths if in_web else api_paths, proof)["report"])
        followup = "Verify the original outcomes newly assigned" in prompt
        if followup and not verifying_assignment:
            verifying_assignment = True
            stage[1] = 0
        side = int("Integrate the ledger page" in prompt or followup)
        read, write = ("read", "write") if mode == "sim" else ("read_file", "write_file")
        stage[side] += 1
        step = stage[side]
        tools = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        value = tools[-1] if tools else "{}"
        if isinstance(value, list):
            value = next(block["text"] for block in value if block.get("type") == "text")
        last = json.JSONDecoder().raw_decode(value)[0] if value.startswith("{") else {}
        if not side:
            if step == 1:
                return tool_stream([(write, {"path": "ledger.py", "content": SERVICE})])
            if step == 2:
                return check("python", ["api_check.py"], api_paths, mode)
            if step == 3:
                results["api"] = last
                return tool_stream(
                    [
                        (
                            "submit_verification",
                            formal_report(api_paths, {local_api: last["process_id"]}),
                        )
                    ]
                )
            return chat_stream()
        if step == 1:
            return tool_stream([("list_handoffs", {})])
        if step == 2:
            grant = last["items"][0]["id"]
            return tool_stream([("read_handoff", {"handoff_id": grant})])
        if step == 3:
            results["adopted"] = last
            if verifying_assignment:
                return tool_stream([(read, {"path": "service.py"})])
            return tool_stream([(write, {"path": "service.py", "content": last["text"]})])
        if step == 4:
            return check("node", ["page-check.cjs"], web_paths, mode)
        if step == 5:
            if needs_decision and not verifying_assignment:
                results["first_local_page"] = last
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {
                                "kind": "needs_decision",
                                "summary": "Page checks passed. Move joint acceptance to the page."
                                if initial_owner == "service"
                                else "Page checks passed. Who owns the joint check?",
                            },
                        )
                    ]
                )
            results["local_before"] = last
            return tool_stream([("run_browser", scenario(grant, web_paths))])
        if step == 6:
            if needs_decision and not verifying_assignment:
                return tool_stream(
                    [
                        (
                            "submit_verification",
                            formal_report(
                                web_paths, {local_web: results["first_local_page"]["process_id"]}
                            ),
                        )
                    ]
                )
            results["broken"] = last
            first_attempt.set()
            await continue_repair.wait()
            return tool_stream([(read, {"path": "adapter.js"})])
        if needs_decision and not verifying_assignment:
            return chat_stream()
        if step == 7:
            return tool_stream(
                [
                    (
                        write,
                        {"path": "adapter.js", "content": FIXED, "expected_digest": last["digest"]},
                    )
                ]
            )
        if step == 8:
            return check("node", ["page-check.cjs"], web_paths, mode)
        if step == 9:
            results["local_after"] = last
            return tool_stream([("run_browser", scenario(grant, web_paths))])
        if step == 10:
            results["repaired"] = last
            return tool_stream(
                [
                    (
                        "submit_verification",
                        formal_report(
                            web_paths,
                            {
                                local_web: results["local_after"]["process_id"],
                                JOINT: last["process_id"],
                            },
                        ),
                    )
                ]
            )
        return chat_stream()

    async def checked_reply(body):
        try:
            return await reply(body)
        except Exception as error:
            fixture_errors.append((stage.copy(), type(error).__name__, str(error)))
            raise

    secret = secrets.token_hex(32)
    async with (
        dispatch_service(
            tmp_path,
            proposals,
            dependencies=[link(0, 1, "Versioned ledger service")],
            source_assignments=claims,
            main_reply=checked_reply,
            browser_host_secret=secret,
            port=browser_listener.getsockname()[1],
        ) as (app, client, *_),
        paired_browser(app, tmp_path / "paired", secret, browser_listener),
    ):
        first = await register(client, source, "API")
        second = await register(client, web, "Web")
        (source / "api_check.py").write_text(API_CHECK, encoding="utf-8")
        for path, content in [
            ("index.html", PAGE),
            ("adapter.js", NEIGHBOR if wrong_record else WRONG),
            ("page-check.cjs", WEB_CHECK),
        ]:
            (web / path).write_text(content, encoding="utf-8")
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("integration"),
            json={
                "database_epoch": epoch,
                "text": "\n".join([local_api, local_web, JOINT]),
                "execution_settings": {
                    "permission_level": "workspace_full",
                    **({"harness_mode": mode} if mode else {}),
                },
                "file_handoffs": [
                    {
                        "producer_workspace_id": first["id"],
                        "recipient_workspace_id": second["id"],
                        "path": "ledger.py",
                        "required_result": "Versioned ledger service",
                    }
                ],
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        notice_count = (
            select(func.count())
            .select_from(notifications)
            .where(
                notifications.c.objective_id == goal,
                notifications.c.purpose == "final",
            )
        )
        try:
            if needs_decision:
                try:
                    await asyncio.wait_for(needs_owner.wait(), 45)
                    async with asyncio.timeout(30):
                        while True:
                            changed = app.state.connections.business.events_committed
                            earlier = (
                                await client.get(f"{ROOT}/objectives/{goal}/requirements")
                            ).json()["items"]
                            if [r["state"] for r in earlier] == [
                                "local_verified",
                                "local_verified",
                                "joint_evidence_required"
                                if initial_owner == "service"
                                else "unassigned",
                            ]:
                                break
                            await changed.wait()
                    if initial_owner == "service":
                        assert earlier[0]["evidence"]["task_id"] == earlier[2]["owner_task_id"]
                        assert earlier[0]["evidence"]["process_ids"] == [
                            results["api"]["process_id"]
                        ]
                        assert not earlier[2].get("evidence")
                        assert len(earlier[2]["participants"]) == 2
                    async with app.state.connections.engine.connect() as connection:
                        assert await connection.scalar(notice_count) == 0
                finally:
                    local_delivery_checked.set()
            await asyncio.wait_for(first_attempt.wait(), 45)
            assert results["broken"].get("exit_code") == 1, results["broken"]
            assert results["broken"]["failed_call_index"] == 4
            if wrong_record:
                assert "did not reopen the resource" in json.dumps(results["broken"]["browser"])
            partial = (await client.get(f"{ROOT}/objectives/{goal}")).json()
            assert partial["closure"] == "open" and not partial.get("completion")
            requirements = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()[
                "items"
            ]
            joint_requirement = next(item for item in requirements if item["text"] == JOINT)
            assert joint_requirement["state"] == "joint_evidence_required"
            observed = joint_requirement["last_joint_attempt"]
            assert observed["process_id"] == results["broken"]["process_id"]
            assert observed["check"]["status"] == "failed"
            assert all(
                "last_joint_attempt" not in item for item in requirements if item["text"] != JOINT
            )
            async with app.state.connections.engine.connect() as connection:
                assert await connection.scalar(notice_count) == 0
                event = events.c
                settled = await connection.scalar(
                    select(event.sequence).where(
                        event.type == "process.status",
                        event.payload_json["status"].as_string() == "exited",
                        event.payload_json["process_id"].as_string() == observed["process_id"],
                    )
                )
                assert settled is not None
                assert await connection.scalar(
                    select(event.sequence)
                    .where(
                        event.sequence > settled,
                        event.type == "hyper.task.changed",
                        event.payload_json["objective_id"].as_string() == goal,
                        event.payload_json["task_id"].as_string()
                        == joint_requirement["owner_task_id"],
                    )
                    .limit(1)
                ), "The open checklist never receives the settled joint observation"
        finally:
            continue_repair.set()
        async with asyncio.timeout(80):
            while True:
                changed = app.state.connections.business.events_committed
                rows = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
                    "items"
                ]
                assert not fixture_errors, fixture_errors
                assert not any(
                    row["activity"] in {"execution_failed", "review_required"} for row in rows
                ), (rows, stage, results)
                for row in rows:
                    if row["activity"] == "execution_finished":
                        detail = (await client.get(ROOT + "/tasks/" + row["id"])).json()
                        if mode:
                            assert detail["execution"]["harness_mode"] == mode
                        assert (
                            detail["execution"]["delivery"]["verification_status"] == "completed"
                        ), detail["execution"]
                if len(rows) == 2 and all(row["activity"] == "execution_finished" for row in rows):
                    break
                await changed.wait()
        assert results["api"]["exit_code"] == results["local_before"]["exit_code"] == 0
        assert results["repaired"].get("exit_code") == results["local_after"]["exit_code"] == 0, (
            results["repaired"]
        )
        assert (
            results["broken"]["validation_snapshot_digest"]
            != results["repaired"]["validation_snapshot_digest"]
        )
        assert results["adopted"]["text"] == SERVICE and results["adopted"]["receipt_id"]
        checklist = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [item["state"] for item in checklist] == [
            "local_verified",
            "local_verified",
            "joint_verified",
        ]
        if initial_owner == "service":
            assert earlier[2]["owner_task_id"] == earlier[0]["owner_task_id"]
            assert checklist[2]["owner_task_id"] == checklist[1]["owner_task_id"]
            producer = (await client.get(f"{ROOT}/tasks/{earlier[2]['owner_task_id']}")).json()
            history = (await client.get(f"/api/v1/sessions/{producer['session_id']}/runs")).json()
            assert [r["id"] for r in history["items"]] == [earlier[0]["evidence"]["run_id"]]
        joint = checklist[2]["evidence"]["joint"]
        assert joint["process_id"] == results["repaired"]["process_id"]
        owner = (await client.get(f"{ROOT}/tasks/{checklist[2]['owner_task_id']}")).json()
        assert owner.get("browser_report") == {
            "process_id": joint["process_id"],
            "report_artifact_id": joint["report_artifact_id"],
            "run_id": joint["run_id"],
            "generation": joint["generation"],
        }
        screenshot_url = f"/api/v1/processes/{joint['process_id']}/browser-screenshots"
        scope = dict(
            session_id=owner["session_id"],
            run_id=joint["run_id"],
            generation=joint["generation"],
            report_id=joint["report_artifact_id"],
        )
        screenshots = await client.get(screenshot_url, params=scope)
        assert screenshots.status_code == 200, screenshots.text
        steps = results["repaired"]["browser"]["steps"]
        index = next(i for i, step in enumerate(steps) if step["tool"] == "browser_take_screenshot")
        (capture,) = screenshots.json()["items"]
        (original_image,) = [a for a in steps[index]["artifacts"] if a["media_type"] == "image/png"]
        assert capture["step"] == index and capture["artifact_id"] == original_image["artifact_id"]
        assert capture["digest"] == original_image["digest"] and capture["filename"].endswith(
            "reopened.png"
        )
        raw = await client.get(f"/api/v1/artifacts/{capture['artifact_id']}/content")
        assert raw.status_code == 200 and raw.content.startswith(b"\x89PNG\r\n\x1a\n")
        for wrong in (
            {"session_id": "other-session"},
            {"generation": scope["generation"] + 1},
            {"report_id": results["broken"]["stdout_artifact_id"]},
        ):
            assert (await client.get(screenshot_url, params={**scope, **wrong})).status_code == 404
        assert joint["source"]["receipt_id"] == results["adopted"]["receipt_id"]
        history_url = ROOT + "/tasks/" + checklist[2]["owner_task_id"] + "/joint-attempts"
        page = (await client.get(history_url, params={"limit": 1, "objective_id": goal})).json()
        assert page["items"] == [joint] and page["next_cursor"]
        older = await client.get(history_url, params={"cursor": page["next_cursor"]})
        assert older.status_code == 200, older.text
        earlier = older.json()["items"]
        assert len(earlier) == 1 and earlier[0]["process_id"] == results["broken"]["process_id"]
        assert [
            (a["check"]["write"]["status"], a["check"]["read"]["status"])
            for a in [earlier[0], joint]
        ] == [
            (201, 200 if wrong_record else 404),
            (201, 200),
        ]
        assert (
            earlier[0]["source"] == joint["source"]
            and earlier[0]["snapshot_digest"] != joint["snapshot_digest"]
        )
        assert (
            joint["check"]["value_confirmed"]
            and earlier[0]["check"]["value_confirmed"] == wrong_record
        )
        assert (
            joint["check"]["resource_confirmed"] and not earlier[0]["check"]["resource_confirmed"]
        )
        detail_url = ROOT + "/objectives/" + goal
        detail = (await client.get(detail_url)).json()
        assert detail["closure"] == "completed" and detail["completion"]["outcome_count"] == 3
        assert (await client.get(detail_url)).json()["completion"]["id"] == detail["completion"][
            "id"
        ]
        messages = (await client.get(detail_url + "/inputs")).json()["items"]
        assert messages[0]["completions"] == [detail["completion"]]
        report_id = detail["completion"]["id"]
        outcomes_url = detail_url + "/deliveries/" + report_id + "/outcomes"
        outcomes = (await client.get(outcomes_url)).json()["items"]
        released = outcomes[2]
        assert released["state"] == "joint_verified"
        assert released["joint_check"] == joint["check"]
        assert released["file_version"] == {
            field: joint["source"][field]
            for field in (
                "handoff_id",
                "producer_task_id",
                "publication_id",
                "publication_version",
                "digest",
                "path",
            )
        }
        assert released["reply"]["task_id"] == checklist[2]["owner_task_id"]
        assert released["reply"]["digest"] == checklist[2]["evidence"]["message_digest"]
        inbox = (await client.get(ROOT + "/notifications", params={"objective_id": goal})).json()
        (report,) = [notice for notice in inbox["items"] if notice["purpose"] == "final"]
        assert (
            report["id"] == report_id
            and report["semantic_revision"] == messages[0]["input_revision"]
        )
        members = await client.get(f"{ROOT}/notifications/{report_id}/sources")
        assert members.status_code == 200, members.text
        sources = [item["source"] for item in members.json()["items"]]
        assert len(sources) == report["source_count"]
        assert any(
            source["task_id"] == checklist[2]["owner_task_id"] and source["digest"]
            for source in sources
        )
        assert detail["completion"]["joint_reports"] == [
            {
                "task_id": checklist[2]["owner_task_id"],
                "process_id": joint["process_id"],
                "artifact_id": joint["report_artifact_id"],
            }
        ]
        rule = messages[0]["file_handoffs"][0]
        progress = await client.post(
            detail_url + "/inputs",
            headers=key("completed-progress"),
            json={"database_epoch": epoch, "text": "/status"},
        )
        assert progress.status_code == 202, progress.text
        readback = (
            await client.get(
                detail_url + "/inputs", params={"input_revision": progress.json()["input_revision"]}
            )
        ).json()["items"][0]
        assert readback["inquiry"]["snapshot"]["closure"] == "completed"
        assert readback["inquiry"]["snapshot"]["delivery_id"] == report_id
        assert (
            readback["inquiry"]["snapshot"]["delivery_revision"]
            == detail["completion"]["input_revision"]
        )
        assert (await client.get(detail_url)).json()["completion"] == detail["completion"]
        if needs_decision:
            async with app.state.connections.business.transaction() as tx:
                withdrawn = await tx.connection.execute(
                    update(mandates)
                    .where(
                        mandates.c.objective_id == goal,
                        mandates.c.scope_refs[2]["kind"].as_string() == "acceptance_assignment",
                    )
                    .values(status="review_required")
                )
                assert withdrawn.rowcount == 1
            changed = (await client.get(detail_url + "/requirements")).json()["items"]
            assert (
                changed[0]["state"] == "local_verified" and changed[2]["state"] == "evidence_stale"
            )
            assert (await client.get(detail_url)).json()["closure"] == "open"
        revoked = await client.post(
            detail_url + "/file-handoffs/" + rule["id"] + "/withdraw",
            headers={**key("withdraw-service"), "If-Match": f'"{rule["version"]}"'},
            json={"database_epoch": epoch},
        )
        assert revoked.status_code == 200, revoked.text
        stale = (await client.get(detail_url)).json()
        assert stale["closure"] == "open" and not stale.get("completion")
        history = (
            await client.get(
                detail_url + "/inputs", params={"input_revision": messages[0]["input_revision"]}
            )
        ).json()["items"]
        assert history[0]["completions"] == [detail["completion"]]
        after = (await client.get(detail_url + "/requirements")).json()["items"]
        assert after[0]["state"] == "local_verified" and after[2]["state"] == "evidence_stale"
        history_outcomes = (await client.get(outcomes_url)).json()["items"]
        assert history_outcomes[0] == outcomes[0]
        assert history_outcomes[2] == {
            "id": released["id"],
            "requirement": released["requirement"],
            "state": "evidence_stale",
        }
        async with app.state.connections.engine.connect() as connection:
            assert await connection.scalar(notice_count) == 1
