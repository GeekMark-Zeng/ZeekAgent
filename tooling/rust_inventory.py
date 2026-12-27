"""Freeze reviewed interfaces and inspect a candidate without executing user work."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "evals/scenarios/core-service-v1.json"
METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
# Each entry identifies a destination and a behavioral check. All gaps block cutover.
OWNERS = {
    "Service": ("B/service", "loopback, readiness and version conflicts"),
    "Events": ("B/events", "reconnect, snapshot, expiration and visibility"),
    "Sessions": ("B/sessions", "reopen, archive, fork, delete and restore"),
    "Messages": ("B/sessions", "paging, revision and quote identity"),
    "Workspaces": ("B/workspaces", "identity, attachment, reassociation and ownership"),
    "Artifacts": ("B/artifacts", "bytes, scope, range and interrupted upload"),
    "Providers": ("C/providers", "capabilities, stream accounting and binding"),
    "Credentials": ("C/credentials", "scope, redaction and revocation"),
    "Processes": ("D/executors", "process tree, exit identity and cancellation"),
    "Approvals": ("D/policy", "one use, stale revisions, denial and revocation"),
    "MCP": ("D/mcp", "trusted command, identity, callback, connection and revocation"),
    "Changes": ("D/files", "snapshot ownership, stale versions, diff and undo"),
    "Operations": ("E/recovery", "unknown effect, attribution and reconciliation"),
    "Runs": ("E/runtime", "request replay, input, cancellation, pause and continuation"),
    "Context": ("E/context", "visibility, retention, recall and invalidation"),
    "Jobs": ("E/scheduler", "admission, lease generation and restart"),
    "Agents": ("G/agents", "scope, inheritance and child boundaries"),
    "HyperAgent": ("G/coordination", "routing, consumption, evidence ownership and closure"),
    "Workflows": ("G/workflows", "versioning, typed branches, pause and restart"),
    "Debug": ("G/workflows", "step, breakpoint and stale control"),
    "Memories": ("G/memory", "origin, scope, index rebuild and deletion"),
    "Skills": ("G/skills", "provenance, permission filtering and import"),
    "Plugins": ("G/extensions", "install preview, confirmation and target changes"),
    "Commands": ("G/commands", "capability and dispatch parity"),
    "Exports": ("G/export", "scope, preview, redaction and unpublished content"),
}
OVERRIDES = {
    "submitRunInput": "E/runtime",
    "getCheckpointDetails": "H/history",
    "listCheckpoints": "H/history",
    "previewResume": "H/history",
    "resumeRun": "H/history",
    "importWorkspace": "H/history",
    "exportWorkspace": "H/history",
    "getRunSnapshot": "E/recovery",
    "getRunMetrics": "F/verification",
    "getRunOutputRate": "C/metering",
    "getHyperReportReview": "F/verification",
    "getHyperRestoreReview": "H/history",
    "listHyperRestoreFiles": "H/history",
}
for _name in ["listAgentTasks", "listAgentTaskMessages", "sendAgentTaskMessage", "cancelAgentTask"]:
    OVERRIDES[_name] = "G/agents"


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value: Any) -> str:
    canonical = json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def routes(spec: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
    result = {}
    seen = set()
    for path, item in spec["paths"].items():
        for method in sorted(METHODS & item.keys()):
            operation = item[method]
            name = operation["operationId"]
            key = f"{method.upper()} {path}"
            if key in result or name in seen:
                raise ValueError(f"Duplicate operation {name} or route {key}")
            seen.add(name)
            group = operation["tags"][0]
            owner = OVERRIDES.get(name, OWNERS[group][0])
            shape = [item.get("parameters", []), operation]
            result[key] = (name, owner, digest(shape))
    return result


def inventory(root: Path) -> dict[str, Any]:
    api = read(root / "contracts/api/openapi/openapi.json")
    operations = routes(api)
    sdk = read(root / "packages/client-sdk/generated/operations.json")
    sdk_routes = {f"{row['method']} {row['path']}": row["id"] for row in sdk}
    if len(sdk_routes) != len(sdk) or sdk_routes != {k: v[0] for k, v in operations.items()}:
        raise ValueError("The desktop SDK and reviewed routes differ")
    events = read(root / "contracts/events/stored-event.schema.json")
    types = events["properties"]["type"]["enum"]
    if len(types) != len(set(types)):
        raise ValueError("Duplicate event type")
    if unknown := OVERRIDES.keys() - set(sdk_routes.values()):
        raise ValueError(f"Unknown owner overrides {sorted(unknown)}")
    interfaces = {}
    for pattern in (
        "contracts/ipc/*.ts",
        "contracts/runtime/*.json",
        "contracts/tools/*.json",
        "contracts/schemas/*.json",
        "contracts/api/*.json",
        "apps/cli/*.py",
        "packages/client-sdk/generated/operations.json",
    ):
        for file in sorted(root.glob(pattern)):
            value = read(file) if file.suffix == ".json" else file.read_text(encoding="utf-8")
            interfaces[file.relative_to(root).as_posix()] = digest(value)
    return {
        "version": api["info"]["version"],
        "path_count": len(api["paths"]),
        "operations": {k: " ".join(v) for k, v in operations.items()},
        "schemas": {k: digest(v) for k, v in api["components"]["schemas"].items()},
        "events": sorted(types),
        "event_schema": digest(events),
        "interfaces": interfaces,
    }


def divergences(before: dict, after: dict) -> list[str]:
    differences = []
    for name in sorted(before.keys() | after.keys()):
        a, b = before.get(name), after.get(name)
        if isinstance(a, dict) and isinstance(b, dict):
            differences.extend(f"{name}/{item}" for item in divergences(a, b))
        elif a != b or name not in before or name not in after:
            differences.append(name)
    return differences


def reviewed_extensions(root: Path, baseline: dict, observed: dict) -> dict[str, str]:
    """Check the entire field-level compatibility extension, including its frozen source."""
    old = read(root / "evals/scenarios/core-service-v1-provider.json")
    if digest(old) != baseline["schemas"]["ProviderDefinition"]:
        raise ValueError("Frozen provider schema and the migration baseline disagree")
    # Only available native routes may omit a legacy worker reference. All
    # integration guards, profile patterns and cloud identity checks remain.
    for index in (0, 3, 4, 5, 6, 8, 11):
        clause = old["allOf"][index]["then"]
        del clause["properties"]["sdk_runtime_ref"]
        clause["required"].remove("sdk_runtime_ref")
    old["properties"]["sdk_runtime_ref"]["description"] = (
        "Optional historical SDK reference. Native adapters do not install or execute an SDK."
    )
    reviewed = {}
    if observed["schemas"].get("ProviderDefinition") == digest(old):
        reviewed["schemas/ProviderDefinition"] = (
            "Optional historical SDK references for native adapters"
        )
    # Both schemas must match their original frozen digests after removing
    # just the new enum member. Never accept a default or authority change.
    path = "contracts/runtime/harness.schema.json"
    definitions = [
        ("interfaces", path, read(root / path)),
        (
            "schemas",
            "HarnessPolicy",
            read(root / "contracts/api/openapi/openapi.json")["components"]["schemas"][
                "HarnessPolicy"
            ],
        ),
    ]
    for group, name, schema in definitions:
        if observed[group].get(name) != digest(schema):
            break
        version = schema.get("properties", {}).get("version", {})
        if version.get("enum") != [1, 2, 3]:
            break
        version["enum"] = [1, 2]
        if digest(schema) != baseline[group][name]:
            break
    else:
        for group, name, _ in definitions:
            reviewed[f"{group}/{name}"] = "Version 3 identifies a self-directed Sim task"
    return reviewed


def compare_surface(baseline: dict, actual: dict) -> dict[str, list[str]]:
    """Compare registered HTTP operations only. Presence cannot establish behavioral parity."""
    expected = {k: row.split()[0] for k, row in baseline["operations"].items()}
    seen = {}
    for entry in actual["operations"]:
        route = entry["method"].upper() + " " + entry["path"]
        if route in seen:
            raise ValueError(f"Duplicate route {route}")
        seen[route] = entry["id"]
    return {
        "missing": sorted(expected.keys() - seen.keys()),
        "extra": sorted(seen.keys() - expected.keys()),
        "mismatched": sorted(k for k in seen.keys() & expected.keys() if seen[k] != expected[k]),
    }


def checklist(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Attribute each observable behavior to a module without asserting that it passed."""
    by_route = routes(spec)
    result = []
    for path, item in spec["paths"].items():
        for method in sorted(METHODS & item.keys()):
            route = f"{method.upper()} {path}"
            name, owner, _ = by_route[route]
            result.append(
                {
                    "route": route,
                    "id": name,
                    "owner": owner,
                    "review": OWNERS[item[method]["tags"][0]][1],
                    "gate": "required",
                }
            )
    return result


def classify_test_files(root: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    for source in (root / "tests").rglob("*.py"):
        body = source.read_text(encoding="utf-8")
        if re.search(r"^\s*(?:from|import)\s+zeekagent\b", body, re.MULTILINE):
            category = (
                "needs_port"
                if source.parent.name not in {"api", "compatibility"}
                else "needs_external_fixture"
            )
        else:
            category = "review_for_reuse"
        counts[category] += 1
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--checklist", action="store_true", help="Print review ownership by route")
    action.add_argument(
        "--snapshot",
        type=Path,
        help="Create a new comparison file without overwriting the baseline",
    )
    action.add_argument(
        "--surface",
        type=Path,
        help="Compare a candidate's registered routes against the frozen contract",
    )
    args = parser.parse_args()
    observed = inventory(ROOT)
    if args.snapshot:
        with args.snapshot.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(observed, output, indent=2, sort_keys=True)
            output.write("\n")
        return 0
    baseline = read(BASELINE)
    reviewed = reviewed_extensions(ROOT, baseline, observed)
    drift = [path for path in divergences(baseline, observed) if path not in reviewed]
    if args.checklist:
        print(json.dumps(checklist(read(ROOT / "contracts/api/openapi/openapi.json")), indent=2))
        return int(bool(drift))
    result = {
        "paths": observed["path_count"],
        "operations": len(observed["operations"]),
        "models": len(observed["schemas"]),
        "events": len(observed["events"]),
        "drift": drift,
        "reviewed_extensions": reviewed,
        "test_file_triage": classify_test_files(ROOT),
    }
    if args.surface:
        gaps = compare_surface(baseline, read(args.surface))
        print(json.dumps(result | {"candidate": gaps}, indent=2))
        return int(bool(drift or any(gaps.values())))
    print(json.dumps(result, indent=2))
    return int(bool(drift))


if __name__ == "__main__":
    raise SystemExit(main())
