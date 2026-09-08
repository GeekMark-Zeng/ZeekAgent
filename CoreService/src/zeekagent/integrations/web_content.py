"""Extract readable text without executing markup, scripts, links, or embedded resources."""

import json
import math
from html.parser import HTMLParser
from typing import Any


def response_value(data: bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("The response contains duplicate JSON keys.")
            result[key] = value
        return result

    def invalid_number(value: str) -> None:
        raise ValueError("The response contains a non-finite number.")

    value = json.loads(data, object_pairs_hook=unique, parse_constant=invalid_number)
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if count > 100000 or depth > 64:
            raise ValueError("The response exceeds its structural budget.")
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("The response contains a non-finite number.")
        if isinstance(item, (dict, list)):
            pending.extend(
                (child, depth + 1) for child in (item.values() if isinstance(item, dict) else item)
            )
    return value


def response_object(data: bytes) -> dict[str, Any]:
    value = response_value(data)
    if not isinstance(value, dict):
        raise ValueError("The response must be an object.")
    return value


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "br", "li", "h1", "h2", "h3", "pre", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "template"} and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in {"p", "div", "li", "h1", "h2", "h3", "pre", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def readable_text(data: bytes, media_type: str, encoding: str) -> str | None:
    if not (
        media_type.startswith("text/")
        or media_type in {"application/json", "application/xhtml+xml", "application/xml"}
    ):
        return None
    try:
        text = data.decode(encoding, "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    if media_type in {"text/html", "application/xhtml+xml"}:
        parser = TextExtractor()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return text.strip()
