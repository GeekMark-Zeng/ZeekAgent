"""Inspect local container prerequisites and reclaim only durably owned environments."""

from typing import Any

from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.operations import Operation
from zeekagent.modules.capabilities.processes.api.container_engine import (
    connect_engine,
    service_label,
    verify_container,
)
from zeekagent.modules.capabilities.processes.api.container_process import joined_thread
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.transactions import Database


class ContainerRuntime:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database, self.settings = database, settings
        self.available = False
        self.diagnostics: list[Diagnostic] = []

    async def initialize(self) -> None:
        self.available = False
        self.diagnostics = []
        if not self.settings.sandbox.enabled:
            return
        client: Any = None
        try:
            client = await joined_thread(connect_engine, self.settings.sandbox)
            owner = service_label(self.settings.data_dir)
            containers = await joined_thread(
                client.containers.list, all=True, filters={"label": "zeek.owner=" + owner}
            )
            for container in containers:
                labels = container.attrs.get("Config", {}).get("Labels", {})
                identifier = labels.get("zeek.operation")
                if not isinstance(identifier, str):
                    continue
                async with self.database.engine.connect() as connection:
                    value = await connection.scalar(
                        select(operations.c.snapshot_json).where(operations.c.id == identifier)
                    )
                if value is None:
                    self.diagnostics.append(
                        Diagnostic(
                            code="unrecognized_container",
                            severity="warning",
                            message="An unrecognized container label was left untouched.",
                        )
                    )
                    continue
                operation = Operation.model_validate(value)
                name = operation.execution_context.environment_id
                if operation.execution_context.mode != "isolated" or name is None:
                    continue
                await joined_thread(verify_container, container, owner, operation.id, name)
                await joined_thread(container.remove, force=True)
            if self.settings.sandbox.image is None:
                raise ValueError("An immutable image must be configured.")
            image = await joined_thread(client.images.get, self.settings.sandbox.image)
            if image.id != self.settings.sandbox.image or image.attrs.get("Os") != "linux":
                raise ValueError("An installed Linux image is required.")
            self.available = True
        except Exception:
            self.diagnostics.append(
                Diagnostic(
                    code="sandbox_unavailable",
                    severity="warning",
                    message="The local Linux container engine or configured image is unavailable. "
                    "Install the sandbox extra and inspect zeekagent-sandbox status.",
                )
            )
        finally:
            if client is not None:
                await joined_thread(client.close)
