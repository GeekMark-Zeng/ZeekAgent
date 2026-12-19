"""Replace settled browser pixels only when exact image artifacts can restore them."""

import base64
import binascii
import hashlib
import json

from langchain_core.messages import ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.internal.runtime.browser_history import (
    completed_browser_outcome,
)
from zeekagent.domain.serialization import canonical_json


def index_browser_images(
    message: ToolMessage,
    *,
    readable_media_types: frozenset[str] | None = None,
    read_artifact_id: str | None = None,
) -> ToolMessage:
    blocks = message.content
    if (
        not isinstance(blocks, list)
        or len(blocks) < 2
        or not isinstance(blocks[0], dict)
        or blocks[0].get("type") != "text"
        or not isinstance(blocks[0].get("text"), str)
    ):
        return message
    try:
        value = json.loads(blocks[0]["text"])
    except (ValueError, RecursionError):
        return message
    if not isinstance(value, dict):
        return message
    if read_artifact_id is not None:
        if message.status != "success" or value.get("artifact_id") != read_artifact_id:
            return message
        references = [value]
    else:
        browser = value.get("browser")
        if (
            not completed_browser_outcome(message, value)
            or not isinstance(browser, dict)
            or browser.get("backend") != "playwright_sdk"
            or not isinstance(browser.get("steps"), list)
        ):
            return message
        references = [
            artifact
            for step in browser["steps"]
            if isinstance(step, dict) and isinstance(step.get("artifacts", []), list)
            for artifact in step.get("artifacts", [])
            if isinstance(artifact, dict) and isinstance(artifact.get("artifact_id"), str)
        ]
    images: list[JsonValue] = []
    for block in blocks[1:]:
        if (
            not isinstance(block, dict)
            or set(block) != {"type", "image_url"}
            or block["type"] != "image_url"
        ):
            return message
        image = block.get("image_url")
        if isinstance(image, dict) and (
            set(image) - {"url", "detail"}
            or image.get("detail") not in (None, "auto", "high", "low", "original")
        ):
            return message
        url = image.get("url") if isinstance(image, dict) else image
        if not isinstance(url, str) or not url.startswith("data:image/"):
            return message
        header, separator, encoded = url.partition(",")
        if not separator or not header.endswith(";base64"):
            return message
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return message
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        media_type = header[5:-7]
        if readable_media_types is not None and media_type not in readable_media_types:
            return message
        source = next(
            (
                item
                for item in references
                if item.get("digest") == digest and item.get("media_type") == media_type
            ),
            None,
        )
        if source is None:
            return message
        images.append({key: source[key] for key in ("artifact_id", "digest", "media_type")})
    return message.model_copy(
        update={
            "content": canonical_json(
                {
                    **value,
                    "archived_images": images,
                    "image_readback": "Use read_artifact with the image artifact_id to inspect "
                    "these exact original pixels. No browser replay is needed. Historical failures "
                    "remain failed; an image reference does not prove visual correctness.",
                }
            )
        }
    )
