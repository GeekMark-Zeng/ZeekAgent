"""Restore exact tool messages, including MCP receipts, from immutable artifacts."""

from langchain_core.messages import ToolMessage

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.errors import ErrorCode, ServiceError


class McpResultLoader:
    def __init__(self, artifacts: ArtifactService):
        self.artifacts = artifacts

    async def __call__(self, artifact_id: str) -> ToolMessage:
        artifact, data = await self.artifacts.content(artifact_id)
        native_tool = artifact.origin.get("kind") == "tool" and artifact.filename in {
            "mcp-result.json",
            "tool-result.json",
        }
        image_readback = (
            artifact.origin.get("kind") == "context"
            and artifact.origin.get("purpose") == "tool_result"
            and artifact.filename == "tool-result.json"
        )
        if not native_tool and not image_readback:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The tool result artifact has a different origin.",
                409,
            )
        message = ToolMessage.model_validate_json(data)
        if image_readback and message.name != "read_artifact":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The image readback artifact has a different tool identity.",
                409,
            )
        return message
