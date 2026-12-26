"""Opt-in offline replay with synthetic projects, authenticated before any action.

ZEEK_NATIVE_BATCH_FIXTURE points to a private directory under .dev holding
request.txt and five project subdirectories. Reconstruct only from the
versioned five-workspace delivery, never from a client or a live database.
The recorded text and all 24 inputs are pinned here only by digest.
"""

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.benchmarks.native_service import launched, paired
from tests.compatibility.native_parallelism import work_item_parallelism
from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    install,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_dispatch_reports import updates
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import archive
from tests.compatibility.test_native_runtime import FINAL, response, route
from tests.compatibility.test_native_verification_browser import LUMEN, VIEWPORTS, action, board

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1"
    or not os.environ.get("ZEEK_NATIVE_BATCH_FIXTURE")
    or os.name != "nt",
    reason="Needs the isolated Windows service and the verified batch replay.",
)

REQUEST = "75f3939ba38826e1852dcea3f4d420bbf8f2b697c0e72bf0e01b153aa8f4bcec"
ARCHIVE = "eebd0458c26f490e9716da39980f3c8bfd60371fc101c68e4909292f11c9ccdc"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fixture():
    root = Path(os.environ["ZEEK_NATIVE_BATCH_FIXTURE"]).absolute()
    assert root.is_relative_to((Path.cwd() / ".dev").resolve()) and root.resolve() == root
    request = (root / "request.txt").read_bytes().decode()
    assert (
        len(request) == 1162 and digest(json.dumps(request, ensure_ascii=False).encode()) == REQUEST
    )
    _, *parts, ending = request.split("\n\n")
    duties = {re.split(r"[:\uff1a]", line, maxsplit=1)[0]: line for line in parts}
    assert len(duties) == 5
    listing = {}
    projects = {}
    for name in duties:
        assert re.fullmatch(r"[A-Za-z]+-[0-9]{4}", name)
        folder = root / name
        assert folder.resolve() == folder and not folder.is_junction() and not folder.is_symlink()
        projects[name] = {}
        for leaf in folder.rglob("*"):
            assert leaf.resolve() == leaf and not leaf.is_symlink() and not leaf.is_junction()
            if leaf.is_dir():
                continue
            assert leaf.is_file() and leaf.stat().st_nlink == 1 and leaf.stat().st_size < 65536
            rel = leaf.relative_to(folder).as_posix()
            raw = leaf.read_bytes()
            projects[name][rel] = raw.decode()
            listing[name + "/" + rel] = "sha256:" + digest(raw)
    assert len(listing) == 24 and digest(json.dumps(listing, sort_keys=True).encode()) == ARCHIVE
    return request, duties, ending, projects


def proposal(duties):
    return {
        "summary": "Verify five offline project deliveries.",
        "proposals": [
            {"outcome": "Deliver " + name, "workspace_reference": name} for name in duties
        ],
        "source_assignments": [
            {"quote": line, "owner_index": i, "participant_indices": [i]}
            for i, line in enumerate(duties.values())
        ],
        "dependencies": [],
    }


def batch(client, endpoint, root, request, duties, *, dispatch=True):
    epoch = install(client, endpoint, dispatch=dispatch)
    ids = {}
    for name in duties:
        folder = root / "ZeekTest" / name
        folder.mkdir(parents=True)
        ids[post(client, "/workspaces", {"root_path": str(folder)})["id"]] = name
    path = objective(
        client,
        epoch,
        request,
        execution_settings={
            "model_ref": MODEL,
            "harness_mode": "standard",
            "verification_strategy": "standard",
            "permission_level": "workspace_full",
        },
    )
    status = wait_plan(client, path)
    assert status["planning"]["status"] == "proposed", status["planning"].get("reason")
    assert status["work_item_count"] == 5 and status["unassigned_required"] == 0
    listing = wait_for(
        client, ROOT + "/tasks?objective_id=" + status["id"], lambda doc: len(doc["items"]) == 5
    )
    tasks = {ids[item["workspace_id"]]: ROOT + "/tasks/" + item["id"] for item in listing["items"]}
    assert set(tasks) == set(duties)
    return path, tasks


def test_original_batch_keeps_common_duties_and_assigns_reporting_to_the_coordinator(tmp_path):
    request, duties, ending, _ = fixture()
    with local_model(route(lambda _: response(json.dumps(proposal(duties))))) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            path, _ = batch(client, endpoint, tmp_path, request, duties, dispatch=False)
            state = resource(client, path)
            claims = resource(client, path + "/requirements")
            assert_design_schema("HyperRequirementPage", claims)
            assert len(claims["items"]) == 6
            (common,) = [item for item in claims["items"] if len(item["participants"]) == 5]
            assert common["separate_acceptance"]
            assert state["synthesis"]["requirements"] == [ending]
            assert len(calls) == 1


# Each local response is tied to an execution in this profile. No previous
# receipt, pre-filled status, tool result or model-generated report is reused.
SUITES = {
    "AtlasPlanner": (
        "python",
        ["-m", "unittest", "-v", "test_planner"],
        5,
        "Multi-resource contention, deterministic selection and invalid graphs.",
    ),
    "MosaicJournal": (
        "python",
        ["-m", "unittest", "-v", "test_journal", "test_acceptance"],
        8,
        "Atomicity, duplicate requests, reopened state and competing writers.",
    ),
    "RillMetrics": (
        "python",
        ["-m", "unittest", "-v", "test_metrics", "test_input_types"],
        10,
        "Window closure, watermark movement and duplicate handling.",
    ),
    "LumenBoard": (
        "node",
        ["--test", "tests/core.test.js"],
        4,
        "Core graph, desktop and narrow layout, dependencies, saved data and recovery.",
    ),
    "QuillQuery": (
        "node",
        ["--test", "tests/query.test.mjs", "tests/readme-escapes.test.mjs"],
        10,
        "Offline queries, error handling and documented escape sequences.",
    ),
}


def cases(project, files):
    cmd, argv, _, _ = SUITES[project]
    yield "run_validation", dict(program=cmd, argv=argv, input_paths=sorted(files))
    if project == "RillMetrics":
        yield "run_validation", dict(program=cmd, argv=["benchmark.py"], input_paths=sorted(files))
    if project == "LumenBoard":
        assert all(digest(files[path].encode()) == value for path, value in LUMEN.items())
        (key,) = re.findall(r"""(?:const|let)\s+KEY\s*=\s*["']([^"']+)["']""", files["app.js"])
        for _, width, height in VIEWPORTS:
            scenario, _ = board(width, height)
            calls = scenario["calls"]

            def graph(tasks, edges, duration):
                return action(
                    "verify_expression",
                    function=(
                        "()=>[Number.parseInt(document.querySelector('#task-count').textContent,10),"
                        "Number.parseInt(document.querySelector('#connection-count').textContent,10),"
                        "Number.parseInt(document.querySelector('#critical-duration').textContent,10)]"
                    ),
                    expected=[tasks, edges, duration],
                )

            calls.extend(
                [
                    action("select_option", target="#prerequisite-select", labels=["Build"]),
                    action("select_option", target="#dependent-select", labels=["Research"]),
                    action("click", target="#connect-form button[type=submit]"),
                    graph(3, 2, 9),
                    action("click", target='button[aria-label^="Edit Design"]'),
                    action("type", target="#task-duration", text="5"),
                    action("press_key", key="Enter"),
                    graph(3, 2, 11),
                    action("click", target='button[aria-label^="Delete Design"]'),
                    graph(2, 0, 4),
                    action("press_key", key="Control+z"),
                    graph(3, 2, 11),
                    action("press_key", key="Control+Shift+z"),
                    graph(2, 0, 4),
                    action("click", target="#undo-btn"),
                    graph(3, 2, 11),
                ]
            )
            export = len(calls)
            restored = action("verify_saved_json", key=key, state="restored")
            calls.extend(
                [
                    action("download", target="#export-btn"),
                    action("corrupt_saved_json", key=key, download_step=export),
                    action("reload"),
                    action("verify_saved_json", key=key, state="protected"),
                    action("click", target="#import-trigger"),
                    action("upload", target="#import-file", download_step=export),
                    restored,
                    action("reload"),
                    restored,
                ]
            )
            yield "run_browser", scenario


def asserted_file(method, files):
    if method.partition(".")[0] + ".py" in files:
        return method.partition(".")[0] + ".py"
    (actual,) = [
        p
        for p, body in files.items()
        if ".test." in p and any("test(" + q + method + q in body for q in ("'", '"'))
    ]
    return actual


def receipt(name, files):
    project = name.partition("-")[0]
    _, _, expected, findings = SUITES[project]
    return (
        f"{name} in its workspace: {expected} tests passed. {findings} "
        f"See README.md and {len(files) - 1} other local files. "
        "Scope is limited to this isolated replay."
    )


def local_assertions(project, ordinal, witnesses):
    # The cohort has three common instructions. The remaining clauses are
    # the original signed project sections, in source order.
    if ordinal < 3:
        return witnesses
    index = ordinal - 3
    methods = {
        "AtlasPlanner": (
            ("contention", "ready_tasks"),
            ("cli_reads",),
            ("contention", "ready_tasks"),
            ("cli_reads", "contention"),
            ("unknown_dependency",),
            ("contention", "empty_plan"),
        ),
        "MosaicJournal": (
            ("receipt_transfer", "valid_minimum"),
            ("batch_atomicity", "atomic_failure", "version_replay"),
            ("batch_atomicity",),
            ("two_concurrent",),
        ),
        "RillMetrics": (
            ("cross_station", "finite_decimal", "closed_window"),
            ("watermark", "windows_are_half_open"),
            ("late_invalid", "timestamp_advances", "integer_and_string", "invalid_primitive"),
            ("generated_cross_station",),
        ),
    }
    if project in methods:
        return [w for w in witnesses if any(k in w["test_name"] for k in methods[project][index])]
    if project == "LumenBoard":
        asserted = (
            {20, 21, 23, 24},
            {29, 33, 35, 37, 39, 41, 45, 48, 50},
            {33, 37, 39},
            {45, 48, 50},
        )[index]
        return [
            w
            for w in witnesses
            if w.get("browser_step") in asserted
            or index == 1
            and w.get("test_path") == "tests/core.test.js"
        ]
    # The query tests exercise interacting clauses and their negative cases
    # through the CLI, including the executable examples from the README.
    return witnesses


def proof(name, files, review):
    available = review["current_execution"]
    witnesses = []
    project = name.partition("-")[0]
    _, _, expected, _ = SUITES[project]
    suite = next((p for p in available if len(p["tests"]) == expected), None)
    if not suite or len(available) != len(list(cases(project, files))):
        return response(
            tool="report_missing_evidence", reason="Missing successful local assertions."
        )
    for method in suite["tests"]:
        witnesses.append(
            dict(
                process_id=suite["process_id"],
                test_path=asserted_file(method, files),
                test_name=method,
            )
        )
    for result in available:
        witnesses.extend(
            dict(process_id=result["process_id"], browser_step=i) for i in result["browser_steps"]
        )
    processes = [p["process_id"] for p in available]
    summary = receipt(name, files)

    def item(subject, refs):
        return {
            "requirement": subject["requirement"],
            "status": "passed",
            "evidence_kind": "execution",
            "evidence": summary,
            "dependency_paths": sorted(files),
            "process_ids": processes,
            "scenario": {
                "given": "An isolated copy matching the pinned project manifest.",
                "when": "Run the original automated suite with the registered interpreter.",
                "then": "The named assertions match their independent expected results.",
                "observed": summary,
                "oracle": "Check each actual result against the isolated test's expected state.",
                "assertions": refs,
            },
        }

    claims = []
    for index, subject in enumerate(review["assigned"]):
        chosen = local_assertions(project, index, witnesses)
        if not chosen:
            return response(
                tool="report_missing_evidence", reason="Unobserved project requirement."
            )
        entry = item(subject, chosen)
        entry["source_passage_ids"] = [subject["label"]]
        entry["criterion_id"] = subject["criterion_id"]
        claims.append(entry)
    for rule in review["checks"]:
        if not any(row["criterion_id"] == rule["id"] for row in claims):
            extra = item(rule, witnesses)
            extra["criterion_id"] = rule["id"]
            claims.append(extra)
    # Specific durable operations are checked through different test methods.
    methods = {
        "input_types": "test_json_input_preserves_numeric_primitive_types",
        "entity_identity": "test_batch_atomicity_idempotency_and_payload_conflict",
        "relationship_integrity": "test_receipt_transfer_persistence_and_version_replay",
        "accepted_transition": "test_valid_minimum_then_following_transfer_succeeds",
        "failure_recovery": "test_atomic_failure_then_valid_write_and_reopened_state",
    }
    for requirement in review["coverage"]:
        kind = requirement["id"]
        if kind == "saved_backup_recovery":
            selected = [v for v in witnesses if "browser_step" in v]
        elif project == "MosaicJournal" and kind in methods:
            selected = [
                v for v in witnesses if v.get("test_name", "").endswith("." + methods[kind])
            ]
        else:
            selected = []
        if not selected:
            return response(
                tool="report_missing_evidence", reason="Required check has no verified source."
            )
        entry = item(requirement, selected)
        entry["coverage_id"] = kind
        claims.append(entry)
    if project in {"LumenBoard", "MosaicJournal"}:
        # The selected assertions stay identical. Exercise both tool wire formats.
        lookup = {
            json.dumps({"process_id": row["process_id"], **source}, sort_keys=True): label
            for row in available
            for label, source in row.get("assertion_refs", {}).items()
        }
        for claim in claims:
            refs = claim["scenario"]["assertions"]
            claim["scenario"]["assertions"] = [
                lookup[json.dumps(ref, sort_keys=True)] for ref in refs
            ]
            # Tests outside the browser's frozen inputs need their own process.
            # Drop redundant IDs only where the cited assertions cover the full claim.
            cited = {ref["process_id"] for ref in refs}
            inputs = [p for row in available if row["process_id"] in cited for p in row["inputs"]]
            if all(any(PurePosixPath(p).is_relative_to(root) for root in inputs) for p in files):
                del claim["process_ids"]
    return response(
        tool="submit_verification",
        name="conclude",
        status="passed",
        summary=summary,
        findings=[],
        dependency_paths=sorted(files),
        affected_paths=review["changed_files"],
        process_ids=processes,
        acceptance_items=claims,
    )


def replay_model(duties, projects, trace):
    def exchange(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            trace["plan"].append(1)
            return response(json.dumps(proposal(duties), ensure_ascii=False))
        if scope := _scope_request(data):
            trace["scope"].append(1)
            return scope
        if reviewer(data):
            intent = assignment(data)
            (name,) = [n for n in duties if n in str(intent["assigned"])]
            trace[name].append(
                (
                    "proof",
                    len(intent["assigned"]),
                    len(intent["coverage"]),
                    [
                        (len(p["tests"]), len(p["browser_steps"]))
                        for p in intent["current_execution"]
                    ],
                )
            )
            return proof(name, projects[name], intent)
        matches = [n for n, line in duties.items() if line[:16] in str(data["messages"])]
        if len(matches) != 1:
            trace["unexpected"].append(1)
            return response("No authorized project was assigned.")
        name = matches[0]
        files = projects[name]
        project = name.partition("-")[0]
        steps = [("write_file", dict(path=path, content=raw)) for path, raw in files.items()]
        steps.extend(cases(project, files))
        seen = _tool_messages(data)
        i = len(seen)
        if i:
            last = seen[-1]
            trace[name].append((i, last.get("exit_code"), tuple(sorted(last))))
            if last.get("error") or last.get("exit_code") not in (0, None) or i > len(steps) + 1:
                return response("Could not confirm all local checks.")
        if i < len(steps):
            tool, arguments = steps[i]
            return response(tool=tool, name="step-" + str(i), **arguments)
        commands = seen[len(files) : len(steps)]
        if not commands or any(p.get("exit_code") != 0 for p in commands):
            return response("Some local results were unavailable.")
        summary = receipt(name, files)
        if i == len(steps):
            return response(
                tool="report_to_coordinator", name="report", kind="result", summary=summary
            )
        return response(summary)

    return exchange


@pytest.mark.skipif(
    os.getenv("STUDIO_LIVE_RUNTIME") != "1",
    reason="Needs a paired isolated native Chromium worker.",
)
async def test_original_five_projects_use_fresh_frozen_execution_in_the_isolated_profile(tmp_path):
    request, duties, ending, projects = fixture()
    trace = {key: [] for key in [*projects, "plan", "scope", "unexpected"]}
    simulate = replay_model(duties, projects, trace)
    with launched(tmp_path / "profile") as (_, key, url):
        async with paired(tmp_path / "browser", key, url):
            with (
                httpx.Client(base_url=url, trust_env=False, timeout=8) as client,
                local_model(route(simulate)) as (endpoint, calls),
            ):
                path, tasks = batch(client, endpoint, tmp_path, request, duties)
                statuses = {}
                completed = []
                for name, task in tasks.items():
                    active = wait_for(client, task, lambda row: row.get("run_id"))
                    run = resource(client, "/runs/" + active["run_id"], FINAL, seconds=40)
                    statuses[name] = run["status"]
                    completed.append((active, run))
                assert all(state == "succeeded" for state in statuses.values()), (statuses, trace)
                state = resource(client, path)
                assert_design_schema("HyperObjectiveDetail", state)
                assert state["closure"] == "completed" and state["completion"]["outcome_count"] == 7
                outcomes = resource(
                    client, path + "/deliveries/" + state["completion"]["id"] + "/outcomes"
                )
                assert_design_schema("HyperDeliveryOutcomePage", outcomes)
                accepted = outcomes["items"]
                assert [row["state"] for row in accepted].count("local_verified") == 6
                assert {digest(row["requirement"].encode()) for row in accepted} == {
                    digest(text.encode()) for text in request.split("\n\n")
                }
                assert sum(len(row.get("peer_evidence", [])) for row in accepted) == 4
                assert state["synthesis"]["requirements"] == [ending]
                assert {r["quote"] for r in state["synthesis"]["citations"]} == {
                    receipt(name, files) for name, files in projects.items()
                }
                (notice,) = updates(client, state["id"], "execution_summary")
                assert len(notice["execution_summary"]) == 5
                assert all(
                    i["verification_status"] == "completed" for i in notice["execution_summary"]
                )
                assert len(updates(client, state["id"], "final")) == 1
                milestones = updates(client, state["id"], "milestone")
                assert {m["source"]["task_id"] for m in milestones} == {
                    t["task_id"] for t in notice["execution_summary"]
                }
                assert len(milestones) == len(updates(client, state["id"], "workspace_report")) == 5
                assert trace["plan"] == [1] and len(trace["scope"]) == 5 and not trace["unexpected"]
                assert len(calls) == 53 == 1 + 5 + sum(1 + len(trace[n]) for n in projects)
                for name, files in projects.items():
                    folder = tmp_path / "ZeekTest" / name
                    assert all(
                        digest((folder / p).read_bytes()) == digest(raw.encode())
                        for p, raw in files.items()
                    )
                samples = [
                    (task, run, resource(client, "/runs/" + run["id"] + "/invocations"))
                    for task, run in completed
                ]
                parallelism = work_item_parallelism(
                    client, state, samples, scenario="five_projects"
                )
                source = notice["execution_summary"][0]
                archive(client, "/workspaces/" + source["workspace_id"])
                assert resource(client, path)["closure"] == "open"
                prior = resource(
                    client, path + "/deliveries/" + state["completion"]["id"] + "/outcomes"
                )
                assert [r["state"] for r in prior["items"]].count("local_verified") == 4
                assert [r["state"] for r in prior["items"]].count("evidence_stale") == 2
                assert [r["state"] for r in prior["items"]].count("review_required") == 1
                assert all(not r.get("synthesis") for r in prior["items"])
                assert len(calls) == 53
    print(json.dumps(parallelism), flush=True)
