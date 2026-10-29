"""Restore exact tool messages, including MCP receipts, from immutable artifacts."""

from langchain_core.messages import ToolMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.api.artifacts import ArtifactService


class McpResultLoader:
    def __init__(self, artifacts: ArtifactService):
        self.artifacts = artifacts

    async def __call__(self, artifact_id: str) -> ToolMessage:
        artifact, data = await self.artifacts.content(artifact_id)
        if artifact.origin.get("kind") != "tool" or artifact.filename not in {
            "mcp-result.json",
            "tool-result.json",
        }:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The tool result artifact has a different origin.",
                409,
            )
        return ToolMessage.model_validate_json(data)
