"""Read MIME metadata from native supported image content block representations."""

from typing import Any


def image_media_type(block: dict[str, Any]) -> str | None:
    media = block.get("mime_type")
    if isinstance(media, str):
        return media
    image = block.get("image_url")
    url = image.get("url") if isinstance(image, dict) else image
    if isinstance(url, str) and url.startswith("data:"):
        return url[5:].split(";", 1)[0]
    return None
