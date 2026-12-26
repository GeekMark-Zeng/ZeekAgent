"""Build a private handoff from the old framework, with no real transport."""

import asyncio
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.compatibility.rust_history.current26 import capture, stopped_copy
from tooling.migration.profile_export import export_profile


def export_case(
    directory: Path, *, answer: bool = True, finished: bool = False, state: str = ""
) -> str:
    directory.mkdir()
    if state in {"previous-11", "previous-12", "unexpected-11"}:
        from tests.compatibility.rust_history.test_profile import _copy

        source = _copy(directory, int(state.split("-")[1]))
        key = "hyperagent.coordinator_model"
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("DELETE FROM zeek_service_meta WHERE key=?", (key,))
            if state == "unexpected-11":
                db.execute(
                    "INSERT INTO zeek_service_meta(key, value_json, version) VALUES(?, ?, 2)",
                    (key, json.dumps({"enabled": True, "dispatch_enabled": True})),
                )
        return publish_revision(directory, source)
    boundary = "pruned" if state in {"no-retention-proof", "wrong-retention-proof"} else state
    if state.startswith("catalog-"):
        from tests.compatibility.rust_history.providers import catalog_case

        source = asyncio.run(catalog_case(directory, state))
    elif state.startswith("pin-"):
        from tests.compatibility.rust_history.managed import coordinator_case

        source = asyncio.run(coordinator_case(directory, state))
    elif state == "browser":
        from tests.compatibility.rust_history.browser import capture_browser

        source = asyncio.run(capture_browser(directory))
    elif state == "adopted":
        from tests.compatibility.rust_history.managed import adopted

        source = asyncio.run(adopted(directory))
    elif state in {"managed", "managed-open", "managed-pin"}:
        from tests.compatibility.rust_history.managed import managed

        source = asyncio.run(
            managed(directory, complete=state != "managed-open", explicit=state == "managed-pin")
        )
    elif state in {"foreign-reservation", "unverified-reservation"}:
        source = asyncio.run(capture(directory, answer=False, state="waiting_input"))
        with closing(sqlite3.connect(source)) as db, db:
            if state == "foreign-reservation":
                changed = db.execute(
                    "UPDATE zeek_development_file_reservations SET executor='workflow:another'"
                )
            else:
                changed = db.execute(
                    "INSERT INTO zeek_development_file_reservations"
                    "(root_key, path_key, development_id, executor, version) "
                    "SELECT root_key, 'other.txt', development_id, executor, version "
                    "FROM zeek_development_file_reservations"
                )
            assert changed.rowcount == 1
    else:
        source = asyncio.run(capture(directory, answer=answer, finished=finished, state=boundary))
    if state in {"probe-workspace", "probe-pin"}:
        with closing(sqlite3.connect(source)) as db, db:
            if state == "probe-workspace":
                db.execute(
                    "UPDATE zeek_jobs SET payload_json=json_set(payload_json,"
                    "'$.binding.workspace_id',(SELECT id FROM zeek_workspaces LIMIT 1),"
                    "'$.binding.provider_scope','workspace') WHERE kind='provider_test'"
                )
            else:
                db.execute(
                    "INSERT INTO zeek_retention_pins"
                    "(target_kind,target_id,owner_kind,owner_id,reason)"
                    " SELECT 'job',id,'session',(SELECT id FROM zeek_sessions LIMIT 1),'Pinned'"
                    " FROM zeek_jobs WHERE kind='provider_test'"
                )
    if boundary != state:
        with closing(sqlite3.connect(source)) as db, db:
            if state == "no-retention-proof":
                db.execute("DELETE FROM zeek_service_meta WHERE key LIKE 'checkpoint-retention:%'")
            else:
                db.execute(
                    "UPDATE zeek_service_meta SET value_json=json_set(value_json,'$.signature',?) "
                    "WHERE key LIKE 'checkpoint-retention:%'",
                    ("sha256:" + "0" * 64,),
                )
    if source == directory / "profile" / "zeek.db":
        source = stopped_copy(source)
    assets = directory / "assets"
    assets.mkdir()
    shutil.copytree(directory / "profile" / "blobs", assets / "blobs")
    shutil.copyfile(directory / "profile" / "config.yaml", assets / "config.yaml")
    agents = directory / "profile" / "agents"
    if agents.exists():
        shutil.copytree(agents, assets / "agents")
    return publish(directory, source, assets)


def publish(directory: Path, source: Path, assets: Path) -> str:
    digest = export_profile(source, assets, directory / "package")
    (directory / "transfer.sha256").write_text(digest, encoding="ascii")
    return digest


def publish_revision(directory: Path, source: Path) -> str:
    profile = directory / "profile"
    profile.mkdir()
    original = source.rename(profile / "zeek.db")
    return publish(directory, stopped_copy(original), directory / "assets")


def export_revisions(root: Path) -> None:
    from tests.compatibility.rust_history.test_profile import _copy

    for revision in range(10, 27):
        directory = root / str(revision)
        directory.mkdir()
        publish_revision(directory, _copy(directory, revision))


async def prune_events(profile: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from zeekagent.adapters.storage.internal.persistence.connections import Connections
    from zeekagent.adapters.storage.internal.persistence.event_log import EventLog
    from zeekagent.config import AppSettings

    legacy = Connections(AppSettings(data_dir=profile))
    await legacy.open()
    try:
        assert legacy.business is not None
        deleted = await EventLog(legacy.business).prune(datetime.now(UTC) + timedelta(days=1))
        assert deleted > 0
    finally:
        await legacy.close()


if __name__ == "__main__":
    if {
        "cutover",
        "cutover-intake",
        "cutover-catalog",
        "cutover-credential",
        "cutover-pruned-events",
        "cutover-inconsistent-events",
    }.intersection(sys.argv[2:]):
        directory = Path(sys.argv[1])
        directory.mkdir()
        if "cutover-intake" in sys.argv[2:]:
            from tests.compatibility.rust_history.managed import intake_policies

            asyncio.run(intake_policies(directory))
        elif {"cutover-catalog", "cutover-credential"}.intersection(sys.argv[2:]):
            from tests.compatibility.rust_history.providers import catalog_case

            state = (
                "catalog-credential"
                if "cutover-credential" in sys.argv[2:]
                else "catalog-workspace"
            )
            asyncio.run(catalog_case(directory, state))
        else:
            asyncio.run(capture(directory, finished=True))
        profile = directory / "profile"
        if "cutover-pruned-events" in sys.argv[2:]:
            asyncio.run(prune_events(profile))
        if "cutover-inconsistent-events" in sys.argv[2:]:
            with closing(sqlite3.connect(profile / "zeek.db")) as db, db:
                db.execute("UPDATE sqlite_sequence SET seq=0 WHERE name='zeek_events'")
        backup = directory / "cold.db"
        shutil.copyfile(profile / "zeek.db", backup)
        assets = directory / "assets"
        assets.mkdir()
        shutil.copytree(profile / "blobs", assets / "blobs")
        shutil.copyfile(profile / "config.yaml", assets / "config.yaml")
        digest = export_profile(backup, assets, directory / "package")
        (directory / "transfer.sha256").write_text(digest, encoding="ascii")
    elif "repeated" in sys.argv[2:]:
        from tests.compatibility.rust_history.test_compact_profile import repeated

        directory = Path(sys.argv[1])
        directory.mkdir()
        copy, assets = repeated(directory)
        digest = export_profile(copy, assets, directory / "package")
        (directory / "transfer.sha256").write_text(digest, encoding="ascii")
    elif "--all-revisions" in sys.argv:
        export_revisions(Path(sys.argv[1]))
    else:
        state = next(
            (
                word
                for word in sys.argv[2:]
                if word
                in {
                    "paused",
                    "waiting_input",
                    "foreign-reservation",
                    "unverified-reservation",
                    "managed",
                    "managed-open",
                    "managed-pin",
                    "catalog-workspace",
                    "catalog-inactive",
                    "catalog-deleted",
                    "catalog-disabled",
                    "catalog-replaced",
                    "catalog-recreated",
                    "catalog-revoked",
                    "pin-reference-type",
                    "pin-owner-type",
                    "pin-owner-only",
                    "pin-unknown",
                    "pin-duplicate",
                    "pin-not-object",
                    "pin-stale",
                    "pin-no-owner",
                    "pin-intact",
                    "pin-implicit",
                    "pin-disabled",
                    "pin-enabled-type",
                    "pin-dispatch-type",
                    "pin-activation-epoch",
                    "previous-11",
                    "previous-12",
                    "unexpected-11",
                    "adopted",
                    "browser",
                    "waiting_approval",
                    "recovery_required",
                    "pruned",
                    "no-retention-proof",
                    "wrong-retention-proof",
                    "metadata",
                    "fragments",
                    "pre-harness",
                    "pre-harness-paused",
                    "probe",
                    "probe-operation",
                    "probe-workspace",
                    "probe-pin",
                }
            ),
            "",
        )
        print(
            json.dumps(
                {
                    "manifest_sha256": export_case(
                        Path(sys.argv[1]),
                        finished="--finished" in sys.argv,
                        answer=state != "waiting_input",
                        state=state,
                    )
                }
            )
        )
