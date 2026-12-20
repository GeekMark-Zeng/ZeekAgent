"""Input diagnostics are derived from authenticated tool observations, not acceptance credit."""

import json

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from tests.runtime.test_sim_revisions import distinct_call_ids as distinct_call_ids
from tests.runtime.test_sim_test_sets import file_exchange, projected
from zeekagent.ports.api.blob_identity import content_digest

SOURCE = r"""import re

def reference(value):
    if not re.fullmatch(r'\d{6}', value):
        raise ValueError
    return value
"""


async def test_development_receives_an_alias_pair_before_the_first_test(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("write", {"path": "reference.py", "content": SOURCE})]],
    )
    row = replies(calls[-1])[-1]
    example = row["input_probes"][0]
    assert example["line"] == 4
    normal, alternate = example["inputs"]
    assert normal.isascii() and normal != alternate and int(normal) == int(alternate)
    assert len(normal) == len(alternate) == 6
    assert "assertion_references" not in row


@pytest.mark.parametrize(
    "body,expected",
    [
        ("return isinstance(units, int)", "boolean_integer"),
        ("return isinstance(units, int) and not isinstance(units, bool)", None),
        ("return type(units) is int", None),
        ("return units.isdigit()", "digit_identity"),
        ("return units.isascii() and units.isdigit()", None),
        ("return re.fullmatch(r'\\d+', units, re.ASCII)", None),
        ("return re.fullmatch(r'[0-9]+', units)", None),
        ("return re.fullmatch(user_pattern, units)", None),
        ("return re.fullmatch(r'(a+)+$' + units, 'x')", None),
        ("return re.fullmatch(r'\\d{9999999}', units)", None),
        ("return re.fullmatch(r'\\d{3}-\\d{2}', units)", "digit_identity"),
        ("return '\\\\d'  # text only", None),
        ("return float(units) < 0", "nonfinite_range"),
        ("n = float(units)\n    return math.isfinite(n) and n >= 0", None),
        ("return date.fromisoformat(units) + timedelta(days=1)", "date_limit"),
        ("return date.fromisoformat(units).isoformat()", None),
        (
            "try:\n        return date.fromisoformat(units) + timedelta(days=1)\n"
            "    except (ValueError, OverflowError):\n        raise ValueError('unsupported date')",
            None,
        ),
        (
            "try:\n        return date.fromisoformat(units) + timedelta(days=1)\n"
            "    except (ValueError, OverflowError):\n        return None",
            None,
        ),
        ("try:\n        db.execute(units)\n    finally:\n        db.commit()", "commit_on_error"),
        ("with sqlite3.connect(units) as db:\n        db.execute('SELECT 1')", "open_connection"),
        ("with closing(sqlite3.connect(units)) as db:\n        pass", None),
        ("with sqlite3.connect(units) as db:\n        pass\n    db.close()", None),
        ("if", None),
    ],
)
def test_probe_is_specific_to_the_operation_and_its_guards(body, expected):
    source = (
        "import re, sqlite3, math\nfrom datetime import date, timedelta\n"
        "def validate(units):\n    " + body + "\n"
    )
    view, _ = projected(file_exchange(source, path="billing/units.py"))
    probes = json.loads(view[-1].text).get("input_probes", [])
    assert [item["kind"] for item in probes] == ([expected] if expected else [])


def test_fix_replaces_current_risk_without_rewriting_history_or_reusing_old_input():
    messages = file_exchange(SOURCE, path="validate.py")
    original, _ = projected(messages)
    assert "input_probes" in original[-1].text
    assert "input_probes" not in messages[-1].text
    messages.extend(
        file_exchange(
            SOURCE.replace(r"\d", "[0-9]"),
            path="validate.py",
            name="edit_file",
            token="b",
            args={
                "expected_digest": content_digest(SOURCE.encode()),
                "edits": [{"old_text": r"\d", "new_text": "[0-9]"}],
            },
        )
    )
    view, _ = projected(messages)
    assert view[:2] == original
    assert "input_probes" not in view[-1].text


@pytest.mark.parametrize("fault", ["owner", "truncated", "digest", "read", "duplicate", "size"])
def test_unverified_or_read_only_source_never_produces_probes(fault):
    messages = file_exchange(
        SOURCE + ("#" * 300_000 if fault == "size" else ""),
        name="read_file" if fault == "read" else "write_file",
        path="numbers.py",
        owner="other" if fault == "owner" else "one",
    )
    if fault == "truncated":
        messages[1].additional_kwargs["zeek_tool_preview"] = True
    if fault == "digest":
        messages[0].tool_calls[0]["args"]["content"] += "\n"
    if fault == "duplicate":
        messages *= 2
    view, _ = projected(messages)
    assert all("input_probes" not in m.text for m in view)


@pytest.mark.parametrize(
    "condition,cases",
    [
        ("3 <= count < 8", [2, 3, 7, 8]),
        ("-2 < count <= 3", [-2, -1, 3, 4]),
        ("7 >= count > 0", [0, 1, 7, 8]),
        ("1 <= count <= 1", [0, 1, 2]),
        ("lo <= count <= hi", []),
        ("0 < count < 1", []),
    ],
)
def test_range_probes_are_derived_from_inclusive_and_exclusive_bounds(condition, cases):
    source = f"def parse(count):\n    return {condition}\n"
    view, _ = projected(file_exchange(source, path="units.py"))
    checks = json.loads(view[-1].text).get("input_probes", [])
    assert [row["inputs"] for row in checks] == ([cases] if cases else [])


def test_raw_date_identity_probe_uses_distinct_spellings_of_one_value():
    from datetime import date

    text = "from datetime import date\ndef parse(s):\n    date.fromisoformat(s)\n    return s\n"
    view, _ = projected(file_exchange(text, path="format.py"))
    row = json.loads(view[-1].text)
    first, second = row["input_probes"][0]["inputs"]
    assert first != second and date.fromisoformat(first) == date.fromisoformat(second)


def test_an_unrelated_edit_does_not_repeat_an_existing_boundary_example():
    messages = file_exchange(SOURCE, path="validate.py")
    messages.extend(
        file_exchange(
            "# doc\n" + SOURCE,
            path="validate.py",
            name="edit_file",
            token="b",
            args={
                "expected_digest": content_digest(SOURCE.encode()),
                "edits": [{"old_text": "import re", "new_text": "# doc\nimport re"}],
            },
        )
    )
    view, _ = projected(messages)
    assert "input_probes" in view[1].text
    assert "input_probes" not in view[-1].text


@pytest.mark.parametrize(
    "body,risk",
    [
        ("doc = json.loads(text)\n    return doc['tag']", True),
        ("return json.loads(text)['tag']", True),
        ("for item in records:\n        doc = json.loads(item)\n        use(doc['data'])", True),
        ("doc = json.loads(text)\n    return doc", False),
        (
            "try:\n        return json.loads(text)['tag']\n"
            "    except Exception:\n        rollback()\n        raise",
            True,
        ),
        ("doc = json.loads(text)\n    doc = validated(doc)\n    return doc['tag']", False),
        (
            "doc = json.loads(text)\n    if not isinstance(doc, dict) or 'tag' not in doc:\n"
            "        return None\n    return doc['tag']",
            False,
        ),
        (
            "try:\n        return json.loads(text)['tag']\n"
            "    except (KeyError, TypeError, ValueError):\n        return None",
            False,
        ),
    ],
)
def test_decoded_structure_needs_shape_validation_before_direct_lookup(body, risk):
    source = "import json\ndef extract(text):\n    " + body + "\n"
    view, _ = projected(file_exchange(source, path="extract.py"))
    probes = json.loads(view[-1].text).get("input_probes", [])
    if risk:
        assert probes[0]["kind"] == "decoded_shape"
        assert probes[0]["inputs"] == [{}, [], None]
    else:
        assert not probes
