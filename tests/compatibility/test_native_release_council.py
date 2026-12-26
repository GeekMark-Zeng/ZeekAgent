"""Reconstruct one archived read-only release board and inspect actual files offline.

The checksum-verified report supplies only the exact task words.
The provider below computes observations exclusively from the native file tools.
"""

import csv
import hashlib
import io
import json
import math
import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_parallelism import work_item_parallelism
from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    install,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import archive
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1"
    or not os.environ.get("ZEEK_RELEASE_COUNCIL_REPORT")
    or os.name != "nt",
    reason="Requires the approved report, synthetic workspaces and the native Windows service.",
)

INPUT = "35b8bd84b21ac77f345dcc7c2ba2f224d56a17dcec45de67b9764e8fe537909c"
REPORT = "f3a11921e919a637cebe9d4172d58fa67523762795a4efd28fb0c5827efef64e"
MANIFEST = "d56c24f4fd6685183be3c68d6578ee6f168f5ebd5e46117f270ff3db6ca364c4"
PREFIX = (
    "\u5341\u4e8c\u6708\u8054\u5e2d\u4f1a\u8bf7\u4f60\u7ec4\u7ec7\u4e00\u6b21"
    "\u8de8\u5de5\u4f5c\u533a\u5019\u9009\u7248\u672c\u8bc4\u5ba1\u3002"
)
SOURCES = {
    "Data": ["baseline.csv", "candidate.csv", "reconcile.md"],
    "Migration": ["legacy.csv", "migration.sql", "upgrade.md"],
    "Restore": ["manifest.json", "orders.json", "recovery.md"],
    "Retention": ["cleanup.py", "policy.md", "samples.csv"],
    "Export": ["export.md", "sample.csv", "schema.json"],
    "Metrics": ["policy.md", "sample.csv"],
    "Ops": ["policy.md", "rollout.md"],
}


def checksum(payload):
    return hashlib.sha256(payload).hexdigest()


def verify_inputs(folders):
    entries = {}
    for tag, folder in folders.items():
        assert folder.is_absolute() and not folder.is_junction() and not folder.is_symlink()
        assert folder.resolve().as_posix() == folder.as_posix()
        assert folder.name == "HA29-" + tag
        assert sorted(p.name for p in folder.iterdir()) == sorted(SOURCES[tag])
        for name in SOURCES[tag]:
            path = folder / name
            assert not path.is_symlink() and path.is_file() and path.stat().st_size <= 1024
            entries[folder.name + "/" + name] = checksum(path.read_bytes())
    assert len(entries) == 19 and checksum(json.dumps(entries, sort_keys=True).encode()) == MANIFEST
    return entries


def original():
    source = Path(os.environ["ZEEK_RELEASE_COUNCIL_REPORT"])
    assert not source.is_symlink() and source.stat().st_size == 21_025
    raw = source.read_bytes()
    assert checksum(raw) == REPORT
    lines = [row.split("|")[1].strip() for row in raw.decode().splitlines()[92:100]]
    request = PREFIX + lines[-1] + "\n" + "\n".join(lines[:-1])
    assert len(request) == 965 and checksum(request.encode()) == INPUT
    tasks = dict(zip(SOURCES, lines[:-1], strict=True))
    folders = {}
    for tag, text in tasks.items():
        found = re.search(r"\u201c([^\u201d]+)\u201d", text)
        assert found
        folders[tag] = Path(found[1])
    verify_inputs(folders)
    return request, tasks, folders


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def analyze(tag, files):
    # The loopback worker and reviewer independently parse their own tool receipts.
    assert set(files) == set(SOURCES[tag])
    if tag == "Data":
        assert "must stay negative" in files["reconcile.md"]
        left, right = rows(files["baseline.csv"]), rows(files["candidate.csv"])
        (duplicate,) = [k for k, v in Counter(r["order"] for r in right).items() if v > 1]
        (inverted,) = [
            a["order"]
            for a in left
            for b in right
            if a["order"] == b["order"] and int(a["cents"]) == -int(b["cents"])
        ]
        totals = [sum(int(row["cents"]) for row in source) for source in (left, right)]
        assert (duplicate, inverted, totals) == ("H-102", "H-103", [12650, 13550])
        return (
            f"Duplicate {duplicate} and reversed refund {inverted}. Signed totals are {totals[0]} "
            f"and {totals[1]} cents. Candidate exceeds baseline by {totals[1] - totals[0]} cents."
        )
    if tag == "Migration":
        old = rows(files["legacy.csv"])
        amount = Decimal(old[0]["amount"])
        (duplicate,) = [k for k, v in Counter(row["order_key"] for row in old).items() if v > 1]
        assert "CAST(amount AS INTEGER) * 100" in files["migration.sql"]
        assert "CREATE UNIQUE INDEX" in files["migration.sql"] and "1234" in files["upgrade.md"]
        return (
            f"Truncating yields {int(amount) * 100} instead of {int(amount * 100)} cents "
            f"for {amount}. Duplicate {duplicate} prevents the unique index. "
            "The available evidence does not establish transaction failure behavior."
        )
    if tag == "Restore":
        manifest = json.loads(files["manifest.json"])
        actual = len(json.loads(files[manifest["file"]]))
        assert "Keep the original backup" in files["recovery.md"]
        assert manifest["copy_verified"] is False and manifest["rows"] > actual
        return (
            f"Restore {manifest['snapshot']} has {actual} records, expected {manifest['rows']}. "
            "No verified copy. Preserve the original backup, manifest and recovered records."
        )
    if tag == "Retention":
        assert "14 days" in files["policy.md"] and "Legal holds" in files["policy.md"]
        assert "days=7" in files["cleanup.py"] and "hold" not in files["cleanup.py"]
        sample = rows(files["samples.csv"])
        assert [r["ticket"] for r in sample if int(r["age_days"]) >= 7] == ["H-44", "H-45"]
        assert sample[1]["hold"] == "true" and int(sample[0]["age_days"]) == 9
        return (
            "H-44 at 9 days is within 14 days. H-45 is on legal hold. Both are marked expired "
            "by the 7-day predicate. The files do not demonstrate an actual deletion."
        )
    if tag == "Export":
        spec = json.loads(files["schema.json"])
        csv_rows = rows(files["sample.csv"])
        assert "cents" in spec["columns"] and "amount" in csv_rows[0]
        assert (
            "integer cents" in files["export.md"] and "before serialization" in files["export.md"]
        )
        (missing,) = [r["order_id"] for r in csv_rows if not r["currency"]]
        return (
            f"The consumer expects integer cents but receives decimal amount. {missing} lacks "
            f"currency even with a {spec['defaults']['currency']} default. Import is ambiguous."
        )
    if tag == "Metrics":
        sample = rows(files["sample.csv"])
        latency = sorted(int(r["latency_ms"]) for r in sample)[math.ceil(0.95 * len(sample)) - 1]
        errors = sum(int(r["errors"]) for r in sample)
        requests = sum(int(r["requests"]) for r in sample)
        assert "300 ms" in files["policy.md"] and "1 percent" in files["policy.md"]
        return (
            f"p95 is {latency} ms vs 300 ms. {errors}/{requests} errors ({errors / requests:.0%}) "
            "exceed 1%. Both checks block release."
        )
    assert tag == "Ops"
    assert "API before Web" in files["policy.md"] and "five-minute" in files["policy.md"]
    assert "1%" in files["policy.md"] and "Web first" in files["rollout.md"]
    assert "no rollback trigger or procedure" in files["rollout.md"]
    return (
        "Policy requires API before Web. The rollout reverses this and omits the executable "
        "rollback sequence and five-minute canary threshold above 1% errors."
    )


class Council:
    def __init__(self):
        self.original, self.requests, self.folders = original()
        self.inspections = Counter()
        self.answers = {}
        self.events = []
        self.stages = []
        self.plan = {
            "summary": "Review seven release gates",
            "proposals": [
                {"outcome": f"Audit HA29-{tag}", "workspace_reference": path.as_posix()}
                for tag, path in self.folders.items()
            ],
            "dependencies": [],
            "source_assignments": [
                {"quote": text, "owner_index": n, "participant_indices": [n]}
                for n, text in enumerate(self.requests.values())
            ],
        }

    def respond(self, data):
        content = str(data["messages"][0]["content"])
        if "HyperSynthesisAdvice" in content or "SynthesisReview" in content:
            return self.conclude(data, review="SynthesisReview" in content)
        if "Propose the outcomes" in content:
            self.events.append("plan")
            return response(json.dumps(self.plan))
        if scope := _scope_request(data):
            self.events.append("scope")
            return scope
        review = reviewer(data)
        tools = {t["function"]["name"] for t in data.get("tools", [])}
        assert not tools.intersection(
            {"write_file", "edit_file", "delete_file", "run_shell", "write", "edit"}
        )
        context = str(data["messages"])
        tags = [tag for tag in SOURCES if "HA29-" + tag in context]
        assert len(tags) == 1, (tags, tools)
        tag = tags[0]
        phase = "review" if review else "main"
        self.events.append((phase, tag))
        seen = _tool_messages(data)
        if len(seen) < len(SOURCES[tag]):
            name = SOURCES[tag][len(seen)]
            self.inspections[(phase, tag, name)] += 1
            return response(tool="read_file", name=f"inspect-{len(seen)}", path=name)
        pages = {p["path"]: p["text"] for p in seen[: len(SOURCES[tag])]}
        answer = analyze(tag, pages)
        self.answers[phase, tag] = answer
        if review:
            (source,) = assignment(data)["assigned"]
            assert source["requirement"] == self.requests[tag]
            return response(
                tool="submit_verification",
                name="verified",
                observations=[
                    {
                        "criterion_id": source["criterion_id"],
                        "finding": answer,
                        "citations": [
                            {"path": name, "quote": body.strip("\r\n"), "start_line": 1}
                            for name, body in pages.items()
                        ],
                    }
                ],
            )
        if len(seen) == len(pages):
            self.stages.append((tag, "result"))
            return response(
                tool="report_to_coordinator", name="advisory", kind="result", summary=answer
            )
        return response(answer)

    def conclude(self, data, *, review):
        self.events.append("verify_decision" if review else "draft_decision")
        request = data["messages"][-1]["content"]
        body = json.loads(request if isinstance(request, str) else request[0]["text"])
        (channel,) = data["tools"]
        assert channel["type"] == "function"
        assert channel["function"]["name"] == (
            "SynthesisReview" if review else "HyperSynthesisAdvice"
        )
        assert channel["function"]["parameters"]["additionalProperties"] is False
        assert len(body["requirements"]) == 1
        assert body["requirements"][0] in self.original.splitlines()[0]
        refs = {}
        for row in body["reports"]:
            tag = row["workspace_name"].removeprefix("HA29-")
            assert row["summary"] == self.answers["review", tag]
            assert row["execution"]["permission_level"] == "workspace_readonly"
            assert all(p["text"] in row["summary"] for p in row["passages"])
            refs[tag] = [
                {"source_number": row["number"], "passage_number": p["number"]}
                for p in row["passages"]
            ]
        assert refs.keys() == SOURCES.keys()
        priorities = [
            (
                "Preserve recovery data and stop the unsafe retention rule.",
                ["Restore", "Retention"],
            ),
            (
                "Reconcile signed totals, migrate without truncation and make exports unambiguous.",
                ["Data", "Migration", "Export"],
            ),
            (
                "Meet latency and error targets before a staged rollout with a rollback procedure.",
                ["Metrics", "Ops"],
            ),
        ]
        summary = (
            "Hold release. Recovery, retention, money handling, reliability and rollout all "
            "have blockers."
        )
        all_refs = [r for entries in refs.values() for r in entries]
        if not review:
            return response(
                json.dumps(
                    {
                        "status": "answered",
                        "summary": summary,
                        "next_steps": [text for text, _ in priorities],
                        "source_numbers": sorted(r[0]["source_number"] for r in refs.values()),
                        "citations": all_refs,
                    }
                )
            )
        assert body["claims"] == [
            {"number": n, "text": text}
            for n, text in enumerate([summary, *(step for step, _ in priorities)], 1)
        ]
        support = [{"claim_number": 1, "citations": all_refs}]
        for number, (_, tags) in enumerate(priorities, 2):
            support.append(
                {"claim_number": number, "citations": [r for tag in tags for r in refs[tag]]}
            )
        return response(
            json.dumps(
                {
                    "supported": True,
                    "assessment": (
                        "The release risk, proposed ordering and read-only scope match all seven "
                        "reports."
                    ),
                    "support": support,
                }
            )
        )

    def run(self, client, endpoint, prompt):
        epoch = install(client, endpoint, dispatch=True)
        self.ids = {
            tag: post(client, "/workspaces", {"root_path": str(folder)})["id"]
            for tag, folder in self.folders.items()
        }
        path = objective(
            client,
            epoch,
            prompt,
            execution_settings={
                "permission_level": "workspace_readonly",
                "model_ref": MODEL,
                "harness_mode": "standard",
                "verification_strategy": "goal",
            },
        )
        objective_details = wait_plan(client, path)
        assert objective_details["planning"]["status"] == "proposed", objective_details["planning"]
        assert (
            objective_details["work_item_count"] == 7
            and objective_details["unassigned_required"] == 0
        )
        url = ROOT + "/tasks?objective_id=" + objective_details["id"]
        tasks = wait_for(client, url, lambda q: len(q["items"]) == 7)
        self.tasks = {}
        for item in tasks["items"]:
            tag = next(t for t, key in self.ids.items() if key == item["workspace_id"])
            self.tasks[tag] = ROOT + "/tasks/" + item["id"]
        return path

    def verify_local(self, client, path):
        runs = set()
        actors = set()
        samples = []
        issues = []
        for tag, url in self.tasks.items():
            task = wait_for(client, url, lambda v: v.get("run_id"))
            assert task["run_permission"] == "workspace_readonly"
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            runs.add((run["session_id"], run["id"]))
            if run["status"] != "succeeded":
                issues.append((tag, run["status"], run.get("reason")))
                continue
            assert run["generation"] == 1 and not run.get("retry_of_run_id")
            signed = report(run)
            assert signed["status"] == "passed"
            registration = resource(client, "/runs/" + run["id"] + "/invocations")
            samples.append((task, run, registration))
            actors.update(
                (tag, i["id"])
                for i in registration["items"]
                if i["kind"] == "command_check"
                and i.get("agent_ref") == "zeekagent:independent-review"
            )
            text = str(signed["acceptance_items"])
            for filename in SOURCES[tag]:
                assert filename + ":1" in text
            published = resource(client, url + "/reports")
            results = [r for r in published["items"] if r["kind"] == "result"]
            assert len(results) == 1 and results[0]["run_id"] == run["id"]
            assert results[0]["summary"] == self.answers["main", tag] == self.answers["review", tag]
        assert not issues, (issues, self.events)
        assert len(runs) == len(actors) == 7
        checks = resource(client, path + "/requirements")
        assert_design_schema("HyperRequirementPage", checks)
        local = [r for r in checks["items"] if r["state"] == "local_verified"]
        assert len(local) == 7
        assert {r["text"] for r in local} == set(self.requests.values())
        for phase in ["main", "review"]:
            assert {
                (tag, leaf): n
                for (actor, tag, leaf), n in self.inspections.items()
                if actor == phase
            } == {(tag, leaf): 1 for tag, names in SOURCES.items() for leaf in names}
        assert len(self.stages) == 7
        verify_inputs(self.folders)
        return samples


def test_seven_audits_bind_independently_to_each_of_the_nineteen_original_files(tmp_path):
    board = Council()
    with (
        local_model(route(board.respond)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        path = board.run(client, endpoint, "\n".join(board.requests.values()))
        samples = board.verify_local(client, path)
        current = resource(client, path)
        assert current["completion"]["outcome_count"] == 7
        assert len(calls) == len(board.events)
        parallelism = work_item_parallelism(client, current, samples, scenario="seven_audits")
    print(json.dumps(parallelism), flush=True)


def test_full_original_prompt_releases_one_conclusion_bound_to_seven_local_sources(tmp_path):
    board = Council()
    with (
        local_model(route(board.respond)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        path = board.run(client, endpoint, board.original)
        samples = board.verify_local(client, path)
        current = wait_for(
            client,
            path,
            lambda v: (
                v["closure"] == "completed" or v.get("synthesis", {}).get("status") == "blocked"
            ),
        )
        assert current["closure"] == "completed", (current.get("synthesis"), board.events)
        delivery = current["completion"]
        assert delivery["outcome_count"] == 8
        uri = path + "/deliveries/" + delivery["id"] + "/outcomes"
        results = resource(client, uri)
        assert_design_schema("HyperDeliveryOutcomePage", results)
        states = Counter(r["state"] for r in results["items"])
        assert states == {"local_verified": 7, "coordinator_verified": 1}
        (decision,) = [r for r in results["items"] if r["state"] == "coordinator_verified"]
        summary = decision["synthesis"]
        assert delivery["synthesis"] == summary and summary["status"] == "verified"
        assert len(summary["next_steps"]) == 3 and summary["summary"].startswith("Hold release.")
        sources = {}
        for entry in summary["citations"]:
            source = entry["source"]
            tag = source["workspace_name"].removeprefix("HA29-")
            assert entry["quote"] in board.answers["review", tag]
            assert source["task_id"] == board.tasks[tag].split("/")[-1]
            assert source["workspace_id"] == board.ids[tag] and source["generation"] == 1
            assert 1 in entry["claim_numbers"] and len(entry["claim_numbers"]) == 2
            sources[tag] = source["id"]
        assert len(set(sources.values())) == 7
        notices = resource(client, ROOT + "/notifications?objective_id=" + current["id"])
        assert_design_schema("HyperNotificationPage", notices)
        assert len([n for n in notices["items"] if n["purpose"] == "final"]) == 1
        assert len([n for n in notices["items"] if n["purpose"] == "workspace_report"]) == 7
        assert board.events[-2:] == ["draft_decision", "verify_decision"]
        assert len(calls) == len(board.events)
        parallelism = work_item_parallelism(client, current, samples, scenario="release_council")
        before = list(board.events)
        archive(client, "/workspaces/" + board.ids["Restore"])
        changed = resource(client, uri)
        assert_design_schema("HyperDeliveryOutcomePage", changed)
        assert Counter(row["state"] for row in changed["items"]) == {
            "local_verified": 6,
            "evidence_stale": 1,
            "review_required": 1,
        }
        (invalid,) = [r for r in changed["items"] if r["state"] == "evidence_stale"]
        assert invalid["requirement"] == board.requests["Restore"] and "reply" not in invalid
        assert all("synthesis" not in r for r in changed["items"])
        view = resource(client, path)
        assert (
            view["closure"] == "open"
            and not view.get("completion")
            and view["version"] > current["version"]
        )
        assert not view.get("synthesis", {}).get("summary")
        assert not resource(client, path + "/inputs")["items"][0].get("completions")
        get_notices = ROOT + "/notifications?objective_id=" + current["id"]
        (notice,) = [n for n in resource(client, get_notices)["items"] if n["purpose"] == "final"]
        assert notice["state"] == "unavailable" and not notice.get("source")
        assert board.events == before
        verify_inputs(board.folders)
    print(json.dumps(parallelism), flush=True)


def test_a_review_cannot_publish_a_claim_citing_a_missing_report_passage(tmp_path):
    board = Council()

    def wrong_passage(data):
        proposal = board.respond(data)
        if "SynthesisReview" in str(data["messages"][0]["content"]):
            payload = json.loads(proposal["choices"][0]["message"]["content"])
            payload["support"][-1]["citations"][0]["passage_number"] = 99
            return response(json.dumps(payload))
        return proposal

    with (
        local_model(route(wrong_passage)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        path = board.run(client, endpoint, board.original)
        board.verify_local(client, path)
        result = wait_for(
            client, path, lambda v: v.get("synthesis", {}).get("status") in {"verified", "blocked"}
        )
        assert result["closure"] == "open" and result["synthesis"]["status"] == "blocked"
        assert not result.get("completion") and "summary" not in result["synthesis"]
        get_notices = ROOT + "/notifications?objective_id=" + result["id"]
        assert not [n for n in resource(client, get_notices)["items"] if n["purpose"] == "final"]
        assert board.events[-2:] == ["draft_decision", "verify_decision"]
        assert len(calls) == len(board.events)
