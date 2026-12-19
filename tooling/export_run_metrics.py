"""Export aggregate evaluation facts from one explicitly selected run using a read-only database."""

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from zeekagent.adapters.storage.internal.application.evaluation_metrics import evaluate_run
from zeekagent.adapters.storage.internal.application.request_metrics import request_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--independent-checks",
        type=Path,
        help="Optional external observations bound to the final review snapshot (max 64 KiB).",
    )
    args = parser.parse_args()
    observations = None
    if args.independent_checks is not None:
        if not args.independent_checks.is_file():
            parser.error("Expected a regular file with independent observations.")
        with args.independent_checks.open("rb") as source:
            observations = source.read(65537)
        if len(observations) > 65536:
            parser.error("Independent observations exceed 64 KiB.")
    database = args.database.resolve(strict=True)
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        row = connection.execute(
            "SELECT snapshot_json FROM zeek_runs WHERE id=?", (args.run_id,)
        ).fetchone()
        if row is None:
            parser.error("The selected run does not exist.")
        run = json.loads(row[0])

        def records(table: str) -> list[dict[str, Any]]:
            return [
                json.loads(row[0])
                for row in connection.execute(
                    f"SELECT snapshot_json FROM {table} WHERE run_id=?", (args.run_id,)
                )
            ]

        usage = {
            row[0]: json.loads(row[1])
            for row in connection.execute(
                "SELECT attempt_id, usage_json FROM zeek_usage_records WHERE run_id=?",
                (args.run_id,),
            )
        }
        phases = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT payload_json FROM zeek_events WHERE run_id=? "
                "AND type='phase.change' ORDER BY sequence",
                (args.run_id,),
            )
        ]
        tool_names = dict(
            connection.execute(
                "SELECT attempt_id, json_extract(payload_json, '$.tool_name') FROM zeek_events "
                "WHERE run_id=? AND type='tool.execution' AND attempt_id IS NOT NULL",
                (args.run_id,),
            )
        )
        attempts = records("zeek_attempts")
        for attempt in attempts:
            if attempt["kind"] == "tool":
                attempt["tool_name"] = tool_names.get(attempt["id"])
        lifecycle = [
            {"at": timestamp, "status": status}
            for timestamp, status in connection.execute(
                "SELECT committed_at, json_extract(payload_json, '$.status') FROM zeek_events "
                "WHERE run_id=? AND type IN ('run.status', 'run.finished') ORDER BY sequence",
                (args.run_id,),
            )
        ]
        argument_rejections = []
        for invocation_id, attempt_id, raw in connection.execute(
            "SELECT m.invocation_id, m.attempt_id, v.snapshot_json FROM zeek_messages m "
            "JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version "
            "JOIN zeek_invocations i ON i.id=m.invocation_id "
            "WHERE i.run_id=? AND m.role='tool'",
            (args.run_id,),
        ):
            for block in json.loads(raw).get("content_blocks", []):
                data = block.get("data")
                if (
                    block.get("type") == "tool_result"
                    and isinstance(data, dict)
                    and data.get("native_invalid_tool_call") is True
                ):
                    argument_rejections.append(
                        {
                            "invocation_id": invocation_id,
                            "attempt_id": attempt_id,
                            "tool_call_id": block["tool_call_id"],
                            "tool_name": block["tool_name"],
                        }
                    )
        try:
            output = evaluate_run(
                run,
                attempts,
                usage,
                records("zeek_processes"),
                phases,
                records("zeek_run_inputs"),
                run_events=lifecycle,
                argument_rejections=argument_rejections,
                independent_checks=observations,
            )
        except ValueError:
            if observations is None:
                raise
            parser.error("Invalid observations or mismatched run, generation or review snapshot.")
        children = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM zeek_invocations WHERE run_id=? AND parent_id IS NOT NULL",
                (args.run_id,),
            )
        }
        estimates = {
            identity: json.loads(detail)
            for identity, detail in connection.execute(
                "SELECT a.id, json_extract(d.value,'$.details') FROM zeek_attempts a "
                "JOIN zeek_contexts c ON c.attempt_id=a.id AND c.invocation_id=a.invocation_id "
                "JOIN json_each(c.snapshot_json,'$.diagnostics') d "
                "WHERE a.run_id=? AND a.kind='model' "
                "AND json_extract(d.value,'$.code')='context_token_estimate'",
                (args.run_id,),
            )
        }
        output["requests"] = request_metrics(
            (
                a["id"],
                a["invocation_id"] in children,
                usage.get(a["id"], {}),
                estimates.get(a["id"], {}),
            )
            for a in attempts
            if a["kind"] == "model"
        )
    print(json.dumps(output, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
