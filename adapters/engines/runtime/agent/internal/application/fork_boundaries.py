"""Expose concrete snapshot metadata and manifest downloads for explicit boundary selection."""

from typing import Any

from sqlalchemy import select

from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.forks import FileBoundary, ForkPreviewCreate


async def describe_boundaries(
    database: Database, identifiers: list[str], anchors: list[Any], request: ForkPreviewCreate
) -> list[FileBoundary]:
    async with database.engine.connect() as connection:
        rows = list(
            (
                await connection.execute(
                    select(file_snapshots).where(
                        file_snapshots.c.id.in_(identifiers),
                    )
                )
            )
            .mappings()
            .all()
        )
        download_rows = list(
            (
                await connection.execute(
                    select(file_snapshots.c.id, artifacts.c.id)
                    .join(
                        artifacts,
                        (
                            artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string()
                            == file_snapshots.c.id
                        )
                        & (
                            artifacts.c.snapshot_json["digest"].as_string()
                            == file_snapshots.c.snapshot_json["manifest"]["digest"].as_string()
                        ),
                    )
                    .where(file_snapshots.c.id.in_(identifiers))
                )
            ).all()
        )
    downloads = {str(row[0]): str(row[1]) for row in download_rows}
    by_id = {row["id"]: row["snapshot_json"] for row in rows}
    result = []
    for identifier in identifiers:
        if identifier not in by_id:
            continue
        candidates = [anchor for anchor in anchors if anchor["snapshot_id"] == identifier]
        selected = next(
            (
                anchor
                for anchor in candidates
                if anchor["exact"]
                and anchor["message_id"] == request.message_id
                and anchor["message_version"] == request.expected_message_version
            ),
            candidates[-1] if candidates else None,
        )
        saved = by_id[identifier]
        artifact = downloads.get(identifier)
        result.append(
            FileBoundary(
                snapshot_id=identifier,
                message_id=selected["message_id"] if selected else None,
                message_version=selected["message_version"] if selected else None,
                message_ordinal=selected["message_ordinal"] if selected else 0,
                at_requested_message=bool(
                    selected
                    and selected["exact"]
                    and selected["message_id"] == request.message_id
                    and selected["message_version"] == request.expected_message_version
                ),
                digest=saved["manifest"]["digest"],
                captured_at=saved["captured_at"],
                kind=saved["kind"],
                head=saved["head"],
                manifest_artifact_id=artifact,
                content_url="/api/v1/artifacts/" + artifact + "/content" if artifact else None,
            )
        )
    return result
