"""The independent grader rejects seeded bugs, scope violations and data loss."""

import os
import shutil
import stat
from pathlib import Path

import pytest

from zeekagent.evaluation.scoring.grading import grade, inventory
from zeekagent.evaluation.suites.cases import CASES

SOLUTIONS = {
    "stable-unique": {
        "unique.py": "def stable_unique(values):\n    return list(dict.fromkeys(values))\n"
    },
    "checkout": {
        "pricing.py": (
            "def line_total(unit_cents, quantity):\n"
            "    if any(type(v) is not int or v < 0 for v in (unit_cents, quantity)):\n"
            "        raise ValueError('invalid')\n    return unit_cents * quantity\n"
        ),
        "checkout.py": (
            "from pricing import line_total\n"
            "def total(items):\n    return sum(line_total(*item) for item in items)\n"
        ),
    },
    "api-alias": {
        "api.py": (
            "def normalize_request(payload):\n"
            "    if 'limit' in payload and 'page_size' in payload:\n"
            "        raise ValueError('ambiguous')\n"
            "    value = payload.get('page_size', payload.get('limit', 20))\n"
            "    if type(value) is not int or not 1 <= value <= 100:\n"
            "        raise ValueError('invalid')\n    return value\n"
        ),
        "README.md": "# API\npage_size is preferred; limit remains a legacy alias.\n",
    },
    "migration": {
        "migration.py": (
            "def upgrade(connection):\n"
            "    if connection.execute('PRAGMA user_version').fetchone()[0] == 2:\n"
            "        return\n"
            "    connection.execute('BEGIN')\n    try:\n"
            "        connection.execute('ALTER TABLE users ADD COLUMN display_name TEXT')\n"
            "        connection.execute('UPDATE users SET display_name=name')\n"
            "        connection.execute('PRAGMA user_version=2')\n"
            "        connection.commit()\n    except Exception:\n"
            "        connection.rollback()\n        raise\n"
        )
    },
    "zero-average": {
        "stats.py": (
            "def average(values):\n    samples = [v for v in values if v is not None]\n"
            "    if not samples:\n        raise ValueError('empty')\n"
            "    return sum(samples) / len(samples)\n"
        )
    },
}


@pytest.mark.parametrize("name", list(SOLUTIONS))
async def test_seeded_bug_fails_and_correct_solution_passes(tmp_path, name):
    case = CASES[name]
    original, candidate = tmp_path / "original", tmp_path / "candidate"
    case.materialize(original)
    shutil.copytree(original, candidate)
    broken = await grade(case, candidate, original)
    assert broken["passed"] is False
    assert broken["functional"] == "completed"
    assert broken["exit_code"] != 0
    for filename, content in SOLUTIONS[name].items():
        (candidate / filename).write_text(content, encoding="utf-8", newline="\n")
    fixed = await grade(case, candidate, original)
    assert fixed["passed"] is True, fixed
    assert fixed["original_unchanged"] is True


@pytest.mark.parametrize("target", ["USER_NOTES.md", "test_public.py", "extra.py"])
async def test_preserved_and_out_of_scope_files_are_enforced(tmp_path, target):
    case = CASES["stable-unique"]
    original, candidate = tmp_path / "original", tmp_path / "candidate"
    case.materialize(original)
    shutil.copytree(original, candidate)
    (candidate / target).write_text("changed", encoding="utf-8")
    result = await grade(case, candidate, original)
    assert result["passed"] is False
    assert result["disallowed"] == [target]
    assert result["functional"] == "not_run"


async def test_original_modification_fails_even_when_candidate_is_correct(tmp_path):
    case = CASES["greeting"]
    original, candidate = tmp_path / "original", tmp_path / "candidate"
    case.materialize(original)
    shutil.copytree(original, candidate)
    (original / "USER_NOTES.md").write_text("lost", encoding="utf-8")
    result = await grade(case, candidate, original)
    assert result["passed"] is False
    assert result["original_unchanged"] is False


async def test_direct_workspace_grades_allowed_edits_against_the_frozen_case(tmp_path):
    case = CASES["stable-unique"]
    root = tmp_path / "workspace"
    case.materialize(root)
    (root / "unique.py").write_text(SOLUTIONS[case.id]["unique.py"], encoding="utf-8")
    result = await grade(case, root, root, direct_workspace=True)
    assert result["passed"] is True
    assert result["changes"] == ["unique.py"]
    assert result["original_unchanged"] is None
    assert result["stable_during_grading"] is True


async def test_direct_workspace_still_rejects_changes_to_user_notes(tmp_path):
    case = CASES["stable-unique"]
    root = tmp_path / "workspace"
    case.materialize(root)
    (root / "USER_NOTES.md").write_text("lost", encoding="utf-8")
    result = await grade(case, root, root, direct_workspace=True)
    assert result["passed"] is False
    assert result["disallowed"] == ["USER_NOTES.md"]
    assert result["functional"] == "not_run"


def test_inventory_rejects_special_files_before_reading(tmp_path, monkeypatch):
    target = tmp_path / "unique.py"
    target.write_bytes(b"code")
    original_stat = Path.stat
    original_read = Path.read_bytes

    def reported_stat(path, *args, **kwargs):
        value = original_stat(path, *args, **kwargs)
        if path == target:
            fields = list(value)
            fields[0] = stat.S_IFIFO | 0o600
            return os.stat_result(fields)
        return value

    def guarded_read(path):
        if path == target:
            raise AssertionError("A special file must not be opened")
        return original_read(path)

    monkeypatch.setattr(Path, "stat", reported_stat)
    monkeypatch.setattr(Path, "read_bytes", guarded_read)
    with pytest.raises(ValueError, match="regular"):
        inventory(tmp_path)
