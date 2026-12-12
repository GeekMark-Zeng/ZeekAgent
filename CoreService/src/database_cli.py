"""Offline database commands; no service or background worker starts here."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.service.api.database_maintenance import (
    DatabaseMaintenance,
    DatabaseSourceChanged,
)
from zeekagent.modules.storage.api.database_schema import UPGRADE_SOURCES
from zeekagent.modules.storage.api.database_upgrade import SCHEMA_REVISION


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="zeekagent database",
        description="Stop the service before backup or restoration. "
        "Database backups do not roll back files or external effects.",
    )
    parser.add_argument("--data-dir", type=Path, help="Original service data directory.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backup", help="Create a consistent SQLite backup with a manifest.")
    sources = sorted(UPGRADE_SOURCES, key=lambda value: int(value.removeprefix("current-")))
    upgrade = (
        f"Upgrade a stopped database from {sources[0]} through {sources[-1]} to {SCHEMA_REVISION}."
    )
    commands.add_parser("upgrade", help=upgrade, description=upgrade)
    commands.add_parser(
        "compact",
        help="Losslessly deduplicate checkpoints, preserve the original, and reclaim space.",
    )
    for name in ("validate", "restore"):
        command = commands.add_parser(name)
        command.add_argument("backup_directory", type=Path)
    commands.add_parser("status", help="Read the interrupted restore journal or review report.")
    activate = commands.add_parser(
        "activate",
        help="Acknowledge the report after reviewing files, credentials, configuration "
        "and external effects; held tasks still require explicit resume.",
    )
    activate.add_argument("--restore-id", required=True)
    activate.add_argument("--review-digest", required=True)
    recover = commands.add_parser(
        "recover", help="Finish or roll back an interrupted database replacement."
    )
    recover.add_argument("action", choices=["finish", "rollback"])
    arguments = parser.parse_args(argv)
    try:
        values = AppSettings.from_environment().model_dump()
        if arguments.data_dir is not None:
            values["data_dir"] = arguments.data_dir
        maintenance = DatabaseMaintenance(AppSettings.model_validate(values))
        output: object
        match arguments.command:
            case "backup":
                output = {"backup_directory": str(maintenance.backup())}
            case "compact" | "upgrade":
                action = (
                    maintenance.compact if arguments.command == "compact" else maintenance.upgrade
                )
                output = action(
                    lambda phase, count: print(f"{phase}: {count}", file=sys.stderr, flush=True)
                )
            case "validate":
                output = maintenance.validate(arguments.backup_directory).model_dump(mode="json")
            case "restore":
                output = maintenance.restore(arguments.backup_directory).model_dump(mode="json")
            case "activate":
                output = maintenance.activate(
                    arguments.restore_id, arguments.review_digest
                ).model_dump(mode="json")
            case "recover":
                restored = maintenance.recover(arguments.action)
                output = restored.model_dump(mode="json") if restored else {"state": "original"}
            case _:
                status = maintenance.status()
                output = status.model_dump(mode="json") if status else {"state": "original"}
    except (ServiceError, DatabaseSourceChanged) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except (ValueError, OSError, sqlite3.Error, RuntimeError):
        print(
            "Database maintenance failed. Check the backup, paths, schema compatibility "
            "and 'database status'; an interrupted restore must be finished or rolled back "
            "before startup.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    print(json.dumps(output, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
