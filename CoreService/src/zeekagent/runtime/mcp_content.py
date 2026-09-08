"""Restore exact native MCP messages from immutable result artifacts."""

from langchain_core.messages import ToolMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.errors import ErrorCode, ServiceError


class McpResultLoader:
    def __init__(self, artifacts: ArtifactService):
        self.artifacts = artifacts

    async def __call__(self, artifact_id: str) -> ToolMessage:
        artifact, data = await self.artifacts.content(artifact_id)
        if artifact.origin.get("kind") != "tool" or artifact.filename != "mcp-result.json":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The MCP result artifact has a different origin.",
                409,
            )
        return ToolMessage.model_validate_json(data)
