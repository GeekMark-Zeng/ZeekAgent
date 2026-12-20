"""Only unambiguous isolated suites can default to a complete current directory."""

import pytest
from langchain_core.messages import AIMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from zeekagent.adapters.engines.langgraph.sim_interface import native_message, public_history


def decode(args, available=("run_validation",)):
    original = AIMessage(content="", tool_calls=[{"name": "run", "args": args, "id": "call"}])
    native = native_message(original, {"run": available})
    assert original.tool_calls[0]["args"] == args
    return native


@pytest.mark.parametrize(
    "argv",
    [
        ["-m", "unittest", "discover", "-v"],
        ["-B", "-m", "unittest", "--verbose", "test_app.Case.test_reopen"],
        ["-m", "unittest", "-v"],
    ],
)
def test_sim_verbose_suite_records_the_authorized_subtree_before_native_checks(argv):
    args = {"program": "python", "cwd": "project/books", "argv": argv}
    native = decode(args)
    expected = {**args, "input_paths": ["project/books"]}
    assert native.tool_calls[0]["name"] == "run_validation"
    assert native.tool_calls[0]["args"] == expected
    (resumed,) = public_history([native])
    assert resumed.tool_calls[0]["args"] == expected
    assert decode(expected).tool_calls == native.tool_calls


@pytest.mark.parametrize(
    "other",
    [
        {"input_paths": ["project/app.py"]},
        {"input_paths": []},
        {"cwd": "."},
        {"cwd": "../foreign"},
        {"cwd": "C:/outside"},
        {"cwd": "foreign/.git"},
        {"cwd": "p*"},
        {"target": "workspace"},
        {"target": "invalid"},
        {"shell": "powershell"},
        {"command": "python -m unittest -v"},
        {"program": "other.exe"},
        {"program": ["python"]},
        {"argv": ["-m", "unittest", "discover", "-s", "../other", "-v"]},
        {"argv": ["-m", "unittest", "-v", "../other.py"]},
        {"argv": ["-c", "print(1)"]},
        {"argv": ["-m", "unittest", ["-v"]]},
    ],
)
def test_sim_never_infers_explicit_external_ambiguous_or_shell_dependencies(other):
    args = {"program": "python", "cwd": "project", "argv": ["-m", "unittest", "-v"], **other}
    native = decode(args, ("run_validation", "run_shell"))
    assert native.tool_calls[0]["args"].get("input_paths") == args.get("input_paths")


async def test_sim_discovery_only_sees_its_complete_subtree_on_disk(execution, tmp_path):
    execution[1].settings.working_copies.include = [
        "file.txt",
        "book/test_book.py",
        "book/data.txt",
    ]
    folder = tmp_path / "project"
    session = await workspace_session(execution, folder)
    (folder / "book").mkdir()
    (folder / "book" / "data.txt").write_text("book")
    (folder / "book" / "test_book.py").write_text(
        "from pathlib import Path\nimport unittest\nclass Book(unittest.TestCase):\n"
        "    def test_view(self):\n"
        "        self.assertEqual(Path('data.txt').read_text(),'book')\n"
        "        self.assertFalse(Path('../file.txt').exists())\n"
    )
    args = {"program": "python", "cwd": "book", "argv": ["-m", "unittest", "discover", "-v"]}
    calls = await execute(execution, session, mode="sim", actions=[[("run", args)]])
    (receipt,) = replies(calls[-1])
    assert receipt["execution_scope"] == "readonly_snapshot" and receipt["exit_code"] == 0, receipt
    assert "Book.test_view" in receipt["stderr"]


@pytest.mark.parametrize("writes", [[], ["file.txt"], None, "", False])
def test_only_empty_write_list_is_redundant_in_explicitly_scoped_validation(writes):
    args = {"program": "python", "argv": ["-m", "unittest", "-v"], "input_paths": ["src"]}
    original = {**args, "write_paths": writes}
    native = decode(original, ("run_validation", "run_shell"))
    assert native.tool_calls[0]["name"] == "run_validation"
    expected = args if writes == [] else original
    assert native.tool_calls[0]["args"] == expected
    assert public_history([native])[0].tool_calls[0]["args"] == expected


def test_an_empty_write_declaration_cannot_choose_or_expand_an_execution_scope():
    args = {"program": "python", "argv": ["-c", "pass"], "write_paths": []}
    shell = decode({**args, "target": "workspace"}, ("run_validation", "run_shell"))
    assert shell.tool_calls[0]["name"] == "run_shell"
    assert shell.tool_calls[0]["args"] == args
    assert decode(args).tool_calls[0]["args"] == args
    assert decode(args, ("run_shell",)).tool_calls[0]["name"] != "run_shell"
