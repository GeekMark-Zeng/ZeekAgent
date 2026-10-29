"""Export aggregate evaluation facts from one explicitly selected run using a read-only database."""

import argparse
import json
import sqlite3
from pathlib import Path

from zeekagent.modules.storage.internal.application.evaluation_metrics import evaluate_run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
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

        def records(table: str) -> list[dict]:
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
        output = evaluate_run(
            run,
            records("zeek_attempts"),
            usage,
            records("zeek_processes"),
            phases,
            records("zeek_run_inputs"),
        )
    print(json.dumps(output, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
