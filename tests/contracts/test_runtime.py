"""Check exported runtime schemas against their public serialization types."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tooling.codegen.runtime_contracts import MODELS, schema


@pytest.mark.parametrize("name", sorted(MODELS))
def test_runtime_contract_tracks_its_model(name):
    path = Path(__file__).parents[2] / "contracts" / (name + ".schema.json")
    actual = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(actual)
    assert actual == schema(MODELS[name])
