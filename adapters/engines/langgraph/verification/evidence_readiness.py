"""One bounded readiness check before independent review. Missing shapes are not verdicts."""

import ast
import asyncio
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, cast

from langchain_core.messages import HumanMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.browser_tools import ASSERTION_TOOLS
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.serialization import canonical_json
from zeekagent.ports.api.snapshots import SnapshotWriter
from zeekagent.verification.browser_interactions import touch_request
from zeekagent.verification.cli_transaction_evidence import (
    LaunchProof,
    _method_index,
    assigned_cli_entry,
    unittest_witness,
)
from zeekagent.verification.entry_readiness import missing_entry_assets
from zeekagent.verification.measurement import MEASURE
from zeekagent.verification.outcome_coverage import missing_browser_shapes
from zeekagent.verification.regression_coverage import is_test_source

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

RESTART = re.compile(r"\brestart(?:ed|ing|s)?\b|\u91cd\u542f", re.I)
RACE = re.compile(
    r"\b(?:independent|concurrent|competing|separate|two)\s+(?:OS |CLI )?processes\b"
    r"|(?:\u72ec\u7acb|\u4e24\u4e2a|\u591a)\u8fdb\u7a0b",
    re.I,
)
ATOMIC = re.compile(r"\batomic(?:ally)?\s+(?:move|reschedul)|\u539f\u5b50\u6539\u671f", re.I)

BROWSER = re.compile(r"\bbrowser\b|playwright|\u6d4f\u89c8\u5668", re.I)
NARROW = re.compile(r"\bnarrow\b|mobile|phone|\u7a84\u5c4f|\u624b\u673a", re.I)
IMPORT = re.compile(
    r"(?:invalid|failed|corrupt)\s+(?:JSON\s+)?import|import.{0,25}(?:failure|preserv)"
    r"|\u5bfc\u5165.{0,16}(?:\u5931\u8d25|\u975e\u6cd5|\u65e0\u6548|\u635f\u574f|\u4fdd\u7559)",
    re.I,
)
UNIT = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(seconds?\b|s\b|\u79d2|"
    r"(?:\u7b14|\u6b21|\u6761|operations?|ops|requests?|events?)?\s*/(?:s\b|\u79d2))",
    re.I,
)
NUMBER = re.compile(r"(?<![a-zA-Z\d_.-])([1-9]\d{3,})(?![a-zA-Z\d_]|\.\d)")
MEASURED = re.compile(
    r"(?:^|[^\w])(?:[a-z_]*_per_second|throughput|rate|elapsed(?:_seconds|_s)?|duration_s)"
    r"""["']?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)""",
    re.I,
)
PERSIST = re.compile(r"replay|restart|relaunch|persist|reopen|rebuild|recover|resume|restore", re.I)
IDEMPOTENCY = re.compile(r"\bidempoten(?:t|ce|cy)\b|\u5e42\u7b49", re.I)
REJECT_CHANGED = re.compile(
    r"\u540c(?:\u4e00)?\u952e\u4e0d\u540c(?:\u5185\u5bb9|\u53c2\u6570)\u62d2\u7edd"
    r"|\breject\b.{0,36}\b(?:different (?:content|payload).{0,24}same key"
    r"|same key.{0,24}different (?:content|payload))\b",
    re.I,
)
SUCCESS_ONLY = re.compile(
    r"\bonly successful\b|\bsuccessful (?:writes|requests) only\b"
    r"|(?:\u4ec5|\u53ea)(?:\u5bf9|\u9650)?\u6210\u529f",
    re.I,
)
REUSABLE_KEY = re.compile(
    r"(?:^|[.!?;\n\u3002\uff1b])\s*(?:"
    r"(?:failed|rejected) requests (?:do not|don't) (?:consume|reserve) (?:the |a )?key\b"
    r"|\u5931\u8d25(?:\u7684)?\u8bf7\u6c42\u4e0d(?:\u4f1a)?\u5360\u7528(?:\u5e42\u7b49)?\u952e)",
    re.I,
)


def _requires_key_identity(text: str) -> bool:
    return bool(
        IDEMPOTENCY.search(text)
        and REJECT_CHANGED.search(text)
        and not SUCCESS_ONLY.search(text)
        and not REUSABLE_KEY.search(text)
    )


def _sizes(text: str) -> list[int]:
    plain = re.sub(r"(?<=\d)[,_](?=\d{3}(?:\D|$))", "", text)
    values = [int(match) for match in NUMBER.findall(plain) if len(match) <= 12]
    for count in re.findall(
        r"([1-9]\d{0,3}|[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])\u4e07", text
    ):
        base = (
            int(count)
            if count.isdecimal()
            else "\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d".index(count) + 1
        )
        values.append(base * 10000)
    return values


def _measurements(text: str) -> dict[str, list[float]]:
    flat = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    result: dict[str, list[float]] = {}
    for value, unit in UNIT.findall(flat):
        if len(value) <= 24:
            result.setdefault("rate" if "/" in unit else "seconds", []).append(float(value))
    for match in MEASURED.finditer(flat):
        value = match[1]
        if len(value) <= 24:
            unit = "seconds" if re.search("elapsed|duration", match[0], re.I) else "rate"
            result.setdefault(unit, []).append(float(value))
    return result


def _numbers(request: str, files: dict[str, str], outputs: list[str]) -> dict[str, str]:
    gaps = {}
    sizes = _sizes(request)
    size = max(sizes) if sizes else None
    current = next(
        (text for text in outputs if (not size or size in _sizes(text)) and _measurements(text)),
        None,
    )
    if not current:
        gaps["workload"] = "Locate the measured workload and requested input count in real output."
        return gaps
    observed = _measurements(current)
    for path, body in files.items():
        if not PurePosixPath(path).name.lower().startswith("readme"):
            continue
        for line in body.splitlines():
            if not MEASURE.search(line) and not (size and size in _sizes(line)):
                continue
            if re.search(
                r"historical|previous|example|\u4e0a\u4e00\u6b21|\u5386\u53f2|\u793a\u4f8b",
                line,
                re.I,
            ):
                continue
            for key, values in _measurements(line).items():
                actual = observed.get(key, [])
                if actual and not any(
                    abs(v - a) <= max(0.001, abs(a) * 0.002) for v in values for a in actual
                ):
                    gaps["readme_measurement"] = (
                        f"Check {path} against the latest scoped measurement. "
                        f"Documented {key}: {values[:3]}. Observed: {actual[:3]}. "
                        "Update current claims or clearly label a historical sample."
                    )
    return gaps


def _requires_browser(request: str, intent: dict[str, Any] | None) -> bool:
    """Admit explicit browser contracts even when the user only describes a UI journey."""
    if BROWSER.search(request):
        return True
    return any(
        outcome["kind"] in {"appearance", "navigation", "backup_restore"}
        or touch_request(outcome["kind"], outcome["requirement"])
        or (outcome["kind"] != "documentation" and bool(outcome.get("viewports")))
        for outcome in (intent or {}).get("acceptance_outcomes", [])
    )


def _browser(
    request: str,
    rows: dict[str, dict[str, Any]],
    actions: dict[str, dict[str, Any]],
    intent: dict[str, Any],
) -> dict[str, str]:
    observed: dict[str, set[int]] = {}
    taps: dict[str, frozenset[int]] = {}
    narrow = False
    protected = False
    for pid, receipt in rows.items():
        scenario = actions.get(pid, {}).get("browser_scenario") or {}
        # Only the verified output projection supplies tap indices. Never infer
        # delivery from the requested actions, even for a successful process.
        indices = receipt.get("touch_steps")
        if isinstance(indices, list):
            taps[pid] = frozenset(i for i in indices if type(i) is int and i >= 0)
        verified: set[int] = set()
        for item in receipt.get("assertion_references", []):
            if not isinstance(item, dict) or item.get("status") != "success":
                continue
            ref = item.get("reference")
            if (
                isinstance(ref, dict)
                and ref.get("process_id") == pid
                and type(ref.get("browser_step")) is int
            ):
                verified.add(ref["browser_step"])
        width = None
        uploaded = False
        assertions = 0
        for i, call in enumerate(scenario.get("calls", [])):
            tool = call["tool"]
            if tool == "browser_resize":
                width = call["arguments"].get("width")
            elif tool == "browser_upload":
                uploaded = True
                assertions = 0
            elif i in verified and tool in ASSERTION_TOOLS:
                observed.setdefault(pid, set()).add(i)
                if type(width) is int and 0 < width <= 480:
                    narrow = True
                if uploaded:
                    assertions += 1
                    protected |= assertions >= 2
    result = missing_browser_shapes(intent, actions, observed, taps)
    if not observed:
        result["browser"] = "No current successful native browser assertion was located."
    if NARROW.search(request) and not narrow:
        result["narrow"] = (
            "Locate a successful assertion in the requested narrow viewport (<=480 CSS px)."
        )
    if IMPORT.search(request) and not protected:
        result["import_protection"] = (
            "Identify both the rejected import and unchanged original data, not only "
            "an error label."
        )
    return result


def _executed_bodies(source: str, names: set[str]) -> dict[str, ast.FunctionDef]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError, ValueError):
        return {}
    methods = {
        (cls.name, method.name): method
        for cls in tree.body
        if isinstance(cls, ast.ClassDef)
        for method in cls.body
        if isinstance(method, ast.FunctionDef)
    }
    found = {}
    for name in sorted(names):
        parts = name.rsplit(".", 2)
        if len(parts) >= 2 and (method := methods.get((parts[-2], parts[-1]))):
            found[name] = method
    return found


def _multiple(node: ast.expr) -> bool:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return len(node.elts) >= 2
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
        if len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
            n = node.args[0].value
            return type(n) is int and n >= 2
    return False


def _processes(body: ast.FunctionDef) -> bool:
    """Find multiple launches in the same observed method, without assuming overlap."""
    nodes = list(ast.walk(body))
    constructors = {"Process", "Popen", "create_subprocess_exec"}
    calls = {
        c: c.func.id if isinstance(c.func, ast.Name) else c.func.attr
        for c in nodes
        if isinstance(c, ast.Call) and isinstance(c.func, (ast.Attribute, ast.Name))
    }
    launches = {node for node, name in calls.items() if name in constructors}
    if len(launches) >= 2:
        return True
    for node in nodes:
        if isinstance(node, ast.For) and _multiple(node.iter):
            if any(launches.intersection(ast.walk(stmt)) for stmt in node.body):
                return True
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            if any(_multiple(gen.iter) for gen in node.generators) and launches.intersection(
                ast.walk(node.elt)
            ):
                return True
    names = set(calls.values())
    return bool(
        ({"ProcessPoolExecutor", "Pool"} & names and {"map", "submit", "starmap"} & names)
        or ("run" in names and {"ThreadPoolExecutor", "Thread"} & names)
    )


def _checks_recovery(intent: dict[str, Any] | None) -> bool:
    return bool(
        {"data_integrity", "recovery"}.intersection((intent or {}).get("verification_risks", []))
    )


def _failure_followed_by_check(body: ast.FunctionDef) -> bool:
    """Look for rejection and a later observation in the same executed test.

    Syntax only suggests where to look. The reviewer must still examine the
    effect, the next operation and persistence with the actual execution.
    """
    failure_end: int | None = None
    for statement in body.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(statement):
            rejected = False
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                method = node.func.attr
                if not method.startswith("assert"):
                    continue
                rejected = method.startswith("assertRaises") or method == "assertFalse"
                if method in {"assertEqual", "assertIs"}:
                    rejected = any(
                        isinstance(arg, ast.Constant) and arg.value is False
                        for arg in node.args[:2]
                    )
            elif isinstance(node, ast.Assert):
                rejected = isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not)
            else:
                continue
            if not rejected and failure_end is not None and node.lineno > failure_end:
                return True
            if rejected:
                failure_end = statement.end_lineno or statement.lineno
    return False


def readiness_gaps(
    request: str,
    changed: list[str],
    files: dict[str, str],
    receipts: dict[str, dict[str, Any]],
    actions: dict[str, dict[str, Any]],
    logs: dict[str, str],
    *,
    launches: dict[str, LaunchProof] | None = None,
    intent: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Find possible gaps in validated inputs. No success or failure opinion is generated."""
    rows = {
        pid: r
        for pid, r in receipts.items()
        if r.get("id") == pid
        and r.get("exit_code") == 0
        and r.get("status") == "exited"
        and r.get("termination_reason") == "completed"
    }
    gaps = {}
    if _requires_key_identity(request):
        for path, body in files.items():
            if (
                path in changed
                and PurePosixPath(path).name.casefold().startswith("readme")
                and REUSABLE_KEY.search(body)
            ):
                gaps["request_identity"] = (
                    f"{path} describes reuse after failure. Compare with the requested "
                    "same-key rule. Check a valid but rejected operation after conditions "
                    "change, both unchanged and with different content. Distinguish input "
                    "errors and transient faults from a completed business decision."
                )
                break
    if MEASURE.search(request):
        outputs = [
            str(r.get("stdout", "")) + "\n" + str(r.get("stderr", "")) for r in rows.values()
        ]
        gaps.update(_numbers(request, files, outputs))
    if _requires_browser(request, intent):
        gaps.update(_browser(request, rows, actions, intent or {}))
    recovery = _checks_recovery(intent)
    if not recovery and not any(check.search(request) for check in (RESTART, RACE, ATOMIC)):
        return gaps
    tests: dict[str, set[str]] = {}
    recovery_checked = False
    restart = False
    race = False
    probes = 0
    entry = assigned_cli_entry([AssignedOutcome("input", 0, len(request), request)], changed)
    for pid in rows:
        action = actions.get(pid, {})
        log = logs.get(pid, "")
        paths = action.get("closed_input_paths") or []
        methods = _method_index(paths, log)
        executed: dict[str, set[str]] = {}
        for (path, _), name in methods.items():
            if name and path in files:
                executed.setdefault(path, set()).add(name)
        for path, names in executed.items():
            script = files[path]
            lines = script.splitlines()
            for name, method in _executed_bodies(script, names).items():
                segment = "\n".join(lines[method.lineno - 1 : method.end_lineno])
                tests.setdefault(path, set()).add(segment)
                if recovery and not recovery_checked:
                    recovery_checked = _failure_followed_by_check(method)
                if RACE.search(request) and not race:
                    race = _processes(method)
                if (
                    entry
                    and RESTART.search(request)
                    and not restart
                    and probes < 16
                    and PERSIST.search(segment)
                ):
                    probes += 1
                    witness = unittest_witness(
                        entry,
                        path,
                        name,
                        script,
                        log,
                        action,
                        proof=launches.get(pid) if launches else None,
                    )
                    if witness and witness[1] >= 2:
                        restart = True
    if recovery and tests and not recovery_checked:
        gaps["failure_transition"] = (
            "No executed named Python test was recognized with rejection followed by a check. "
            "For a failed write, check prior state after reopening and then a valid retry. "
            "Reuse an equivalent current test if the syntax was not recognized."
        )
    if RESTART.search(request) and entry and not restart:
        gaps["process_restart"] = (
            "No named test with separate launches of the real CLI was located. "
            "Reopening a database connection is not a process restart. Verify replay "
            "and query after relaunch."
        )
    if RACE.search(request) and not race:
        gaps["process_competition"] = (
            "Identify independent contenders for the same resource and assert the final state. "
            "Sequential attempts alone do not show a race."
        )
    if ATOMIC.search(request) and not any(
        re.search(r"reschedul|move|change_time", method, re.I)
        and re.search(r"assertRaises|conflict|invalid|reject|fail|assertFalse", method, re.I)
        and re.search(r"query|select |list|before|original|unchanged|preserv", method, re.I)
        for methods_run in tests.values()
        for method in methods_run
    ):
        gaps["atomic_failure"] = (
            "Verify that a rejected atomic update leaves the original record intact."
        )
    return gaps


def _frozen_text(
    store: SnapshotWriter, manifest: FileManifest, changed: list[str]
) -> dict[str, str]:
    selected = set(changed)
    files = {}
    budget = 4 * 1024 * 1024
    for item in manifest.files:
        if item.path not in selected or item.byte_length > min(1024 * 1024, budget):
            continue
        if is_test_source(item.path) or PurePosixPath(item.path).name.casefold().startswith(
            "readme"
        ):
            files[item.path] = store.blobs.read(item.digest, item.byte_length).decode(
                "utf-8", "replace"
            )
            budget -= item.byte_length
    return files


async def check_readiness(
    parent: "FileToolMiddleware",
    state: dict[str, Any],
    snapshot: dict[str, Any],
    after: FileManifest,
    changed: list[str],
    automatic: bool,
) -> dict[str, Any] | None:
    if (
        not changed
        or state.get("entry_readiness_checked")
        or state.get("verification_cursor")
        or state.get("zeek_replay_delivery")
        or parent.configuration.workflow_parent
        or not parent.mutations
    ):
        return None
    store = parent.mutations.writes.store
    missing = {}
    if any(PurePosixPath(path).name.casefold() in {"index.html", "index.htm"} for path in changed):
        missing = await asyncio.to_thread(missing_entry_assets, store, after, changed)
    policy = parent.configuration.harness
    gaps: dict[str, str] = {}
    if automatic and policy and policy.enables("automatic_evidence_binding"):
        assigned = await assigned_sources(parent)
        text = "\n".join(row.local_text or row.text for row in assigned) or "\n".join(
            msg.text
            for msg in state.get("messages", [])
            if isinstance(msg, HumanMessage)
            and msg.additional_kwargs.get("zeek_turn_id") == parent.run.turn_id
            and not msg.additional_kwargs.get("zeek_runtime_context")
        )
        needs_tests = any(expr.search(text) for expr in (MEASURE, RESTART, ATOMIC, RACE)) or (
            _checks_recovery(state.get("intent"))
            and any(p.endswith(".py") and is_test_source(p) for p in changed)
        )
        needs_receipts = needs_tests or _requires_browser(text, state.get("intent"))
        needs_sources = needs_tests or _requires_key_identity(text)
        if needs_sources or needs_receipts:
            from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
                CommandObservations,
                reusable_processes,
            )

            observations = CommandObservations({}, {}, {})
            receipts = (
                await reusable_processes(parent, snapshot, observations=observations)
                if needs_receipts
                else {}
            )
            selected = (
                changed
                if needs_tests
                else [
                    path
                    for path in changed
                    if PurePosixPath(path).name.casefold().startswith("readme")
                ]
            )
            files = (
                await asyncio.to_thread(_frozen_text, store, after, selected)
                if needs_sources
                else {}
            )
            gaps = await asyncio.to_thread(
                readiness_gaps,
                text,
                changed,
                files,
                receipts,
                observations.actions,
                observations.logs,
                launches=observations.launches,
                intent=state.get("intent"),
            )
    if not missing and not gaps:
        return None
    guidance = (
        "A changed page references local assets not present in the fixed snapshot. "
        "Check the quoted paths within your permissions. Complete the entry or verify "
        "its generated "
        "resources before handing off again. Preserve file ownership. An unavailable "
        "resource is not passing evidence.\n" + canonical_json(cast(JsonValue, missing))
        if missing
        else ""
    )
    if gaps:
        guidance += (
            "\nBefore independent review, the service could not locate these evidence shapes. "
            "Reuse any adequate current receipts. Resolve only real gaps within the "
            "original scope. "
            "Do not repeat passing checks or broaden the requirements. State "
            "unavailable checks honestly. "
            "These observations do not establish a verdict. Quoted data:\n"
            + canonical_json(cast(JsonValue, gaps))
        )
    return {
        "entry_readiness_checked": True,
        "verification_status": "entry_incomplete",
        "execution_finished": False,
        "task_boundary_passed": False,
        "zeek_workflow_stage": "implementation",
        "messages": [
            *state["messages"],
            HumanMessage(
                content=guidance, additional_kwargs={"zeek_runtime_context": "entry_readiness"}
            ),
        ],
    }
