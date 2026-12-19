"""Recover unambiguous inline-code quoting without changing report facts."""

import json
import re
from typing import Any


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result and json.dumps(result[key], sort_keys=True, allow_nan=False) != json.dumps(
            value, sort_keys=True, allow_nan=False
        ):
            raise ValueError("Ambiguous duplicate report field.")
        result[key] = value
    return result


def read_report_json(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_unique_object)
    except ValueError:
        pass
    if not text.strip().startswith("{") or not text.strip().endswith("}"):
        return None
    # Only a balanced single-backtick span already inside a JSON string can be
    # repaired. Never infer fields, fix prose, or reinterpret structural delimiters.
    output: list[str] = []
    inside, escaped, changed = False, False, False
    index = 0
    while index < len(text):
        char = text[index]
        if escaped:
            output.append(char)
            escaped = False
        elif char == "\\" and inside:
            output.append(char)
            escaped = True
        elif char == '"':
            inside = not inside
            output.append(char)
        elif char == "`" and inside:
            end = text.find("`", index + 1)
            if end <= index + 1 or "\n" in text[index:end]:
                return None
            span = text[index + 1 : end]
            replacements: list[str] = []
            span_escaped = False
            for offset, value in enumerate(span):
                if span_escaped:
                    replacements.append(value)
                    span_escaped = False
                elif value == "\\":
                    replacements.append(value)
                    span_escaped = True
                elif value == '"':
                    if re.match(r"\s*[:,{}]", span[offset + 1 :]):
                        return None
                    replacements.append('\\"')
                    changed = True
                else:
                    replacements.append(value)
            output.extend(("`", "".join(replacements), "`"))
            index = end
        else:
            output.append(char)
        index += 1
    if not changed:
        return None
    try:
        return json.loads("".join(output), object_pairs_hook=_unique_object)
    except ValueError:
        return None
