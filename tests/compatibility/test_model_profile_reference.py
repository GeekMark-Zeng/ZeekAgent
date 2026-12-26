"""The offline reference generator reads data literals only."""

import runpy
from pathlib import Path

import pytest

GENERATOR = Path(__file__).resolve().parents[2] / "tooling/codegen/model-profile-reference.py"


def test_source_statements_and_unrelated_fields_are_never_loaded():
    extract = runpy.run_path(str(GENERATOR))["facts"]
    source = b"""
raise RuntimeError("Source package code must not run")
_PROFILES: dict = {"id": {"vision": True, "tool_calling": False, "max_output_tokens": 12}}
"""
    assert extract(source) == {"id": {"tool_calling": False, "max_output_tokens": 12}}


def test_non_literal_catalogs_cannot_execute_during_reference_updates(tmp_path):
    extract = runpy.run_path(str(GENERATOR))["facts"]
    marker = tmp_path / "executed"
    source = f"_PROFILES: dict = __import__('pathlib').Path({str(marker)!r}).touch()"
    with pytest.raises(ValueError):
        extract(source.encode())
    assert not marker.exists()


@pytest.mark.parametrize("record", ['"image_inputs": 0', '"max_output_tokens": True'])
def test_incorrect_capability_types_are_rejected_before_export(record):
    extract = runpy.run_path(str(GENERATOR))["facts"]
    source = '_PROFILES: dict = {"id": {' + record + "}}"
    with pytest.raises(ValueError, match="Unexpected type"):
        extract(source.encode())
