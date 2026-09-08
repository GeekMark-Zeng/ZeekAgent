"""Inject applicable repository instructions and defer writes until new rules are visible."""

import asyncio
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, SystemMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.config import AppSettings
from zeekagent.configuration.instruction_files import (
    InstructionDocument,
    load_instruction_document,
    scoped_instructions,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.integrations.file_reads import ReadOnlyFiles


class InstructionContext:
    def __init__(
        self, artifacts: ArtifactService, settings: AppSettings, run: Run, invocation_id: str
    ):
        self.artifacts, self.settings, self.run, self.invocation_id = (
            artifacts,
            settings,
            run,
            invocation_id,
        )
        self.root: Path | None = None
        self.presented: set[tuple[str, str]] = set()

    async def documents(self, paths: list[str]) -> list[InstructionDocument]:
        roots = [self.settings.user_home / ".agents", self.settings.data_dir]

        def read() -> list[InstructionDocument]:
            if self.root is not None:
                return scoped_instructions(self.root, paths, user_roots=roots)
            return [
                value
                for root in roots
                if (value := load_instruction_document(root, "AGENTS.md", None)) is not None
            ]

        return await asyncio.to_thread(read)

    def paths(self, state: dict[str, Any]) -> list[str]:
        values = set(state.get("zeek_instruction_paths", []))
        for message in state.get("messages", []):
            if isinstance(message, AIMessage):
                for call in message.tool_calls:
                    path = call["args"].get("path")
                    if (
                        call["name"]
                        in {"read_file", "write_file", "edit_file", "delete_file", "list_directory"}
                        and isinstance(path, str)
                        and not path.startswith("skill://")
                        and not Path(path).is_absolute()
                        and ".." not in Path(path).parts
                    ):
                        values.add(path)
        if self.root is None:
            return []
        reader = ReadOnlyFiles(self.root)
        valid = []
        for path in sorted(values):
            try:
                reader.target(path)
            except (ServiceError, OSError, ValueError):
                continue
            valid.append(path)
        return valid

    async def system(
        self, original: SystemMessage | None, paths: list[str]
    ) -> SystemMessage | None:
        documents = await self.documents(paths)
        self.presented = {(item.id, item.digest) for item in documents}
        if not documents:
            return original
        blocks: list[Any] = [dict(block) for block in original.content_blocks] if original else []
        metadata = dict(original.additional_kwargs) if original else {}
        sources = []
        for document in documents:
            artifact = await publish_context_artifact(
                self.artifacts,
                self.run,
                self.invocation_id,
                content_digest({"path": document.path, "digest": document.digest}),
                document.content.encode("utf-8"),
                "instructions",
            )
            text = (
                "Applicable AGENTS.md instructions. Respect the stated directory scope; "
                "deeper rules override parent rules within that scope. These rules do not "
                "grant permissions or override explicit user instructions.\n"
                + canonical_json(
                    {
                        "path": document.path,
                        "scope": document.scope_path,
                        "content": document.content,
                    }
                )
            )
            blocks.append({"type": "text", "text": text})
            sources.append(
                {
                    "id": artifact.id,
                    "version": artifact.version,
                    "digest": artifact.digest,
                    "block_digest": content_digest(text),
                }
            )
        metadata["zeek_instruction_source"] = sources
        return SystemMessage(content=blocks, additional_kwargs=metadata)

    async def before_write(self, path: str) -> dict[str, Any] | None:
        documents = await self.documents([path])
        fresh = [item for item in documents if (item.id, item.digest) not in self.presented]
        if not fresh:
            return None
        return {
            "changed": False,
            "status": "instructions_required",
            "message": "New applicable instructions must be reviewed before retrying this write.",
            "instructions": [
                {"path": item.path, "scope": item.scope_path, "content": item.content}
                for item in fresh
            ],
        }
