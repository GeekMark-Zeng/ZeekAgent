"""Validate declared installed package bytes before using mutable local execution paths."""

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.api.package_files import read_archive
from zeekagent.modules.capabilities.files.api.resource_files import resource_path
from zeekagent.modules.storage.api.blobs import BlobStore
from zeekagent.modules.storage.api.installation_tables import (
    installation_plans,
    plugin_components,
    plugin_installations,
)
from zeekagent.modules.storage.api.transactions import Database


async def validate_plugin(database: Database, settings: AppSettings, plugin_id: str) -> None:
    async with database.engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    select(plugin_installations.c.root, installation_plans.c.payload_json)
                    .join(
                        installation_plans,
                        installation_plans.c.id == plugin_installations.c.plan_id,
                    )
                    .where(
                        plugin_installations.c.id == plugin_id,
                        plugin_installations.c.deleted.is_(False),
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The plugin installation is unavailable.", 404
        )
    payload, root = row["payload_json"], Path(row["root"])

    def verify() -> None:
        try:
            data = BlobStore(settings.data_dir, settings.installations.max_archive_bytes).read(
                payload["archive_digest"], payload["archive_bytes"]
            )
            expected = read_archive(data, settings.installations)
            modes = set(payload["package"].get("executable_paths", []))
            for relative, content in expected.items():
                path = resource_path(root, relative)
                with path.open("rb") as source:
                    if source.read(settings.installations.max_file_bytes + 1) != content:
                        raise OSError("Installed bytes changed")
                if sys.platform != "win32" and bool(path.stat().st_mode & 0o111) != (
                    relative in modes
                ):
                    raise OSError("Installed executable mode changed")
        except (OSError, ServiceError) as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The installed package failed integrity validation. "
                "Restore its reviewed bytes before use.",
                409,
            ) from error

    await asyncio.to_thread(verify)


async def validate_component(database: Database, settings: AppSettings, resource_id: str) -> None:
    async with database.engine.connect() as connection:
        plugin_id = await connection.scalar(
            select(plugin_components.c.plugin_id).where(
                plugin_components.c.resource_id == resource_id
            )
        )
    if plugin_id is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The plugin component owner is unavailable.", 404
        )
    await validate_plugin(database, settings, plugin_id)
