"""The modular design contract must bundle into its distributed JSON copy."""

import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

import yaml

ENTRY = Path(__file__).parents[3] / "Docs/reference/api/openapi/openapi.yaml"


@lru_cache
def document(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def bundle(value, source: Path):
    if isinstance(value, str) and value.startswith("../openapi.yaml#"):
        return "#" + value.split("#", 1)[1]
    if isinstance(value, list):
        return [bundle(item, source) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"$ref", "x-json-event-schema"} and isinstance(item, str) and "#" in item:
            name, fragment = item.split("#", 1)
            if not name:
                result[key] = item
                continue
            target = (source.parent / name).resolve()
            if target == ENTRY.resolve():
                result[key] = "#" + fragment
                continue
            assert key == "$ref", (key, item)
            resolved = document(target)
            for part in fragment.lstrip("/").split("/"):
                resolved = resolved[unquote(part).replace("~1", "/").replace("~0", "~")]
            result.update(bundle(resolved, target))
        else:
            result[key] = bundle(item, source)
    return result


def test_modular_openapi_bundles_to_the_distributed_json_contract():
    expected = json.loads(ENTRY.with_suffix(".json").read_text(encoding="utf-8"))
    assert bundle(document(ENTRY), ENTRY) == expected
