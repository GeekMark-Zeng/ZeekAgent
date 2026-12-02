"""Deliver read-only findings from the authorized sources and native browser observations."""

import asyncio
import json
import os
import secrets
import sys

import pytest

from tests.api.hyperagent_paired_browser import browser_listener as browser_listener
from tests.api.hyperagent_paired_browser import paired_browser
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name


def inferred_implementation(_):
    return {
        **decision("research"),
        "verification_risks": ["data_integrity"],
        "acceptance_outcomes": [
            {
                "requirement": "Implement rejection of invalid imports through the live form.",
                "kind": "data_semantics",
                "viewports": [],
                "persistent": True,
            }
        ],
    }


def audit_report(original, paths, finding, process=None):
    receipts = [process] if process else []
    return {
        "status": "passed",
        "summary": "The requested audit was completed.",
        "user_answer": finding,
        "findings": [finding],
        "affected_paths": [],
        "dependency_paths": paths,
        "process_ids": receipts,
        "acceptance_items": [
            {
                "requirement": original,
                "status": "passed",
                "evidence_kind": "execution" if process else "inspection",
                "evidence": finding,
                "dependency_paths": paths,
                "process_ids": receipts,
            }
        ],
    }


async def audit_result(client, goal):
    (task,) = await dispatched(client, goal, 1)
    async with asyncio.timeout(40):
        while True:
            response = await client.get(f"/api/v1/runs/{task['run_id']}")
            assert response.status_code == 200, response.text
            run = response.json()
            if run["status"] == "succeeded":
                break
            assert run["status"] not in {"failed", "recovery_required"}, run
            await asyncio.sleep(0.1)
    phase = next(entry for entry in reversed(run["phases"]) if entry["phase"] == "verify")
    return phase["details"]["reports"]["acceptance"]


@pytest.mark.parametrize("changed", [True, False], ids=["corrected", "republished-unchanged"])
async def test_only_a_changed_published_audit_gets_a_new_independent_verdict(tmp_path, changed):
    project = tmp_path / "audit" / "project"
    original = f'Reconcile the records in before.csv against after.csv in "{project}".'
    paths = ["before.csv", "after.csv"]
    inaccurate = "Both ledgers have three rows."
    correction = "The baseline contains three rows and the candidate contains two."
    publications, assessments = [], []

    async def respond(body):
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream([("read_file", {"path": p}) for p in paths])
            revised = correction in str(body["messages"])
            assessments.append(revised)
            candidate = audit_report(original, paths, correction)
            if not revised:
                candidate.update(
                    status="blocked",
                    summary="The published candidate overcounts the second ledger.",
                )
                candidate["acceptance_items"][0]["status"] = "blocked"
            return json_stream(candidate)
        if any(t["function"]["name"] == "report_to_coordinator" for t in body.get("tools", [])):
            if not publications or (assessments and len(publications) == 1):
                value = correction if publications and changed else inaccurate
                publications.append(value)
                return tool_stream(
                    [("report_to_coordinator", {"kind": "result", "summary": value})]
                )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [dict(outcome="Audit ledger counts", workspace_reference=str(project))],
        source_assignments=[
            dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
        intent_reply=inferred_implementation,
    ) as (_, client, *_):
        await register(client, project)
        (project / paths[0]).write_text("id\n1\n2\n3\n", encoding="utf-8")
        (project / paths[1]).write_text("id\n1\n2\n", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "correct-audit")
        report = await audit_result(client, goal)
        assert publications == [inaccurate, correction if changed else inaccurate]
        assert assessments == ([False, True] if changed else [False])
        assert report["report"]["status"] == ("passed" if changed else "blocked")
        result = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert result["closure"] == ("completed" if changed else "open")


@pytest.mark.parametrize("all_sources", [True, False], ids=["both-sources", "one-omitted"])
async def test_csv_audit_uses_original_scope_and_requires_both_sources(tmp_path, all_sources):
    workspace = tmp_path / "data" / "project"
    original = (
        f'Reconcile the duplicate orders in candidate.csv against baseline.csv in "{workspace}".'
    )
    paths = ["candidate.csv", "baseline.csv"]
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    finding = "Order 9 appears twice in candidate.csv and once in baseline.csv."

    async def respond(body):
        if schema_name(body) != "VerificationReport":
            return chat_stream()
        if not any(message["role"] == "tool" for message in body["messages"]):
            return tool_stream(
                [("read_file", {"path": path}) for path in paths[: 2 if all_sources else 1]]
            )
        return json_stream(audit_report(original, paths, finding))

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Audit duplicate orders", "workspace_reference": str(workspace)}],
        source_assignments=[claim],
        main_reply=respond,
        intent_reply=inferred_implementation,
    ) as (_, client, *_):
        await register(client, workspace)
        (workspace / "candidate.csv").write_text("id\n9\n9\n", encoding="utf-8")
        (workspace / "baseline.csv").write_text("id\n9\n", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "audit-csv")
        report = await audit_result(client, goal)
        endpoint = f"{ROOT}/objectives/{goal}"
        (requirement,) = (await client.get(endpoint + "/requirements")).json()["items"]
        if all_sources:
            assert report["report"]["status"] == "passed", report["report"]
            assert report["report"]["findings"] == [finding]
            assert set(next(iter(report["inspections"].values()))) == set(paths)
            assert requirement["state"] == "local_verified"
            assert (await client.get(endpoint)).json()["closure"] == "completed"
        else:
            assert report["report"]["status"] == "blocked"
            assert "baseline.csv" in report["report"]["summary"]
            assert requirement["state"] != "local_verified"


@pytest.mark.parametrize("exercise", [False, True], ids=["inspect-results", "perform-restore"])
async def test_unnamed_restore_evidence_cannot_substitute_for_an_actual_recovery(
    tmp_path, exercise
):
    project = tmp_path / "restore"
    original = (
        f"\u5728\u201c{project}\u201d"
        "\u6838\u5bf9\u5907\u4efd\u6e05\u5355\u548c\u6062\u590d\u7ed3\u679c\uff0c"
        "\u7ed9\u51fa\u9884\u671f\u4e0e\u5b9e\u6709\u884c\u6570\uff0c"
        "\u4ee5\u53ca\u80fd\u5426\u5ba3\u5e03\u6062\u590d\u6210\u529f\u3002"
    )
    if exercise:
        original = (
            original.rstrip("\u3002")
            + "\uff0c\u5e76\u5b9e\u9645\u6267\u884c\u4e00\u6b21\u6062\u590d\u6f14\u7ec3\u3002"
        )
    paths = ["manifest.json", "rows.json"]
    finding = "Expected 3, recovered 2. Preserve the backup."
    owner_read = False
    returned_empty = False

    async def respond(body):
        nonlocal owner_read, returned_empty
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream([("read_file", {"path": p}) for p in paths])
            if not exercise and not returned_empty:
                returned_empty = True
                return chat_stream().replace('"Hello"', '""')
            return json_stream(audit_report(original, paths, finding))
        if not owner_read and any(
            t["function"]["name"] == "read_file" for t in body.get("tools", [])
        ):
            owner_read = True
            return tool_stream([("read_file", {"path": p}) for p in paths])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Review restore evidence", "workspace_reference": str(project)}],
        source_assignments=[
            dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
        intent_reply=(lambda _: decision("question")) if exercise else inferred_implementation,
    ) as (_, client, *_):
        await register(client, project)
        (project / paths[0]).write_text('{"expected":3}', encoding="utf-8")
        (project / paths[1]).write_text("[1,2]", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "restore-findings")
        result = await audit_result(client, goal)
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        if exercise:
            assert detail["closure"] == "open"
            assert result["report"]["status"] != "passed"
        else:
            assert detail["closure"] == "completed", result["report"]
            assert list(result["inspections"].values()) == [paths]
            assert result["report"]["findings"] == [finding]
            assert result["report"]["acceptance_items"][0]["evidence"] == finding


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires the installed Electron host and native Windows validation",
)
@pytest.mark.parametrize("reload", [True, False], ids=["observed-loss", "missing-reload"])
async def test_browser_audit_delivers_an_observed_defect_only_with_a_reload(
    tmp_path, browser_listener, reload
):
    workspace = tmp_path / "web" / "project"
    original = (
        "Use the real local browser to check Save sample and reload in release.html "
        f'against acceptance.md in "{workspace}".'
    )
    paths = ["release.html", "acceptance.md"]
    secret = secrets.token_hex(32)
    finding = "Save displayed a draft, and reload showed that it was lost."
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    scenario = [
        {"tool": "browser_click", "arguments": {"target": "#save"}},
        {"tool": "browser_verify_text_visible", "arguments": {"text": "Draft saved"}},
    ]
    if reload:
        scenario += [
            {"tool": "browser_reload", "arguments": {}},
            {"tool": "browser_verify_text_visible", "arguments": {"text": "No draft"}},
        ]

    async def respond(body):
        if schema_name(body) != "VerificationReport":
            return chat_stream()
        results = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        if not results:
            return tool_stream([("read_file", {"path": path}) for path in paths])
        if len(results) == len(paths):
            return tool_stream(
                [("run_browser", {"entry_path": paths[0], "input_paths": paths, "calls": scenario})]
            )
        content = results[-1]
        if isinstance(content, list):
            content = next(block["text"] for block in content if block.get("type") == "text")
        receipt, _ = json.JSONDecoder().raw_decode(content)
        if receipt.get("exit_code") != 0:
            return json_stream(
                {
                    **audit_report(original, paths, finding),
                    "status": "blocked",
                    "acceptance_items": [],
                }
            )
        return json_stream(audit_report(original, paths, finding, receipt["process_id"]))

    async with (
        dispatch_service(
            tmp_path,
            [
                {
                    "outcome": "Observe whether the draft persists",
                    "workspace_reference": str(workspace),
                }
            ],
            main_reply=respond,
            source_assignments=[claim],
            intent_reply=inferred_implementation,
            port=browser_listener.getsockname()[1],
            browser_host_secret=secret,
        ) as (app, client, *_),
        paired_browser(app, tmp_path / "browser", secret, browser_listener, background=True),
    ):
        await register(client, workspace)
        (workspace / "release.html").write_text(
            '<!doctype html><button id="save">Save sample</button><p id="draft">No draft</p>'
            '<script>document.querySelector("#save").onclick = () => '
            'document.querySelector("#draft").textContent = "Draft saved";</script>',
            encoding="utf-8",
        )
        (workspace / "acceptance.md").write_text(
            "The saved draft must remain after reload.\n", encoding="utf-8"
        )
        goal = await accepted(client, await allow_dispatch(client), original, "audit-browser")
        report = await audit_result(client, goal)
        objective = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        if reload:
            assert report["report"]["status"] == "passed", report["report"]
            assert report["report"]["findings"] == [finding]
            assert report["receipts"][0]["exit_code"] == 0
            assert objective["closure"] == "completed"
        else:
            assert report["report"]["status"] == "blocked"
            assert "reload" in report["report"]["summary"]
            assert objective["closure"] == "open"
