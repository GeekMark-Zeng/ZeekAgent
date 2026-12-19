"""An explicitly assigned CLI transaction must be judged through its real entry point."""

import pytest

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.cli_transaction_evidence import (
    assigned_cli_entry,
    unittest_witness,
)


@pytest.mark.parametrize(
    ("task", "paths", "expected"),
    [
        ("Build a Python CLI.", ["project/book.py", "project/test_booking.py"], "project/book.py"),
        ("\u4ea4\u4ed8\u547d\u4ee4\u884c\u7a0b\u5e8f", ["project/book.py"], "project/book.py"),
        ("Build the command-line program.", ["book.py", "helper.py"], None),
        ("Build the CLI and a browser UI.", ["book.py"], None),
        ("Build a scheduler.", ["book.py"], None),
        ("Build a Python CLI.", ["test_book.py"], None),
        ("Build a CLI.", ["pkg/__main__.py", "pkg/cli.py", "pkg/store.py"], "pkg/__main__.py"),
        ("Build a CLI.", ["pkg/__main__.py", "other/cli.py"], None),
        ("Build a CLI.", ["pkg/__main__.py", "pkg/sub/__main__.py"], None),
        ("Build a CLI.", ["pkg/__main__.py", "pkg/ui.vue"], None),
        ("Build a CLI to run scripts/other.py.", ["book.py"], None),
        ("Build a CLI.", ["book.py", "web/index.html"], None),
    ],
)
def test_unnamed_cli_binding_uses_only_an_unambiguous_frozen_entry(task, paths, expected):
    assert assigned_cli_entry([AssignedOutcome("input", 0, len(task), task)], paths) == expected


@pytest.mark.parametrize(
    ("variant", "count"),
    [
        ("real", 2),
        ("skipped", 0),
        ("other_file", 0),
        ("deferred", 1),
        ("rebound", 0),
        ("generator", 0),
        ("shadow", 0),
        ("decorated", 0),
    ],
)
def test_only_executed_local_cli_helpers_support_a_persistent_command(variant, count):
    source = (
        "import subprocess, sys, unittest\nfrom pathlib import Path\n"
        "BASE = Path(__file__).resolve().parent\nAPP = BASE / 'book.py'\n"
        "class Checks(unittest.TestCase):\n"
        "    def test_commit(self):\n"
        "        def cli(*args):\n"
        "            result = subprocess.run([sys.executable, str(APP), *args], "
        "capture_output=True)\n"
        "            self.assertEqual(result.returncode, 0)\n"
        "            return result.stdout\n"
        "        cli('commit')\n"
        "        self.assertIn(b'ok', cli('reopen'))\n"
    )
    if variant == "other_file":
        source = source.replace("'book.py'", "'other.py'")
    if variant == "deferred":
        source = source.replace("cli('reopen')", "lambda: cli('reopen')")
    if variant == "rebound":
        source = source.replace("cli('commit')", "cli = lambda *args: b'ok'\n        cli('commit')")
    if variant == "generator":
        source = source.replace("return result.stdout", "yield result.stdout")
    if variant == "shadow":
        source = source.replace("def cli(*args)", "def cli(*args, APP='other.py')")
    if variant == "decorated":
        source = source.replace("def cli(*args)", "@replace\n        def cli(*args)")
    log = "test_commit (test_booking.Checks.test_commit)\r\r\nCheck reopen. ... "
    log += "skipped 'local'" if variant == "skipped" else "ok"
    witness = unittest_witness(
        "task/book.py",
        "task/test_booking.py",
        "test_booking.Checks.test_commit",
        source,
        log,
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-m", "unittest", "-v"],
            "closed_input_paths": ["task/test_booking.py", "task/book.py"],
        },
    )
    assert witness == (("task/book.py", count) if count else None)


@pytest.mark.parametrize(
    "variant",
    [
        "sibling",
        "other",
        "redirected",
        "rebound",
        "mutated",
        "escaped",
        "dynamic",
        "shadow",
        "skipped",
    ],
)
def test_a_shared_argv_prefix_must_still_launch_the_bound_script_in_both_processes(variant):
    source = """import subprocess, sys, unittest
from pathlib import Path
SCRIPT = Path(__file__).with_name("stock.py")
class Checks(unittest.TestCase):
    def test_restart(self):
        cli = [sys.executable, str(SCRIPT), "--db", str(self.db)]
        write = subprocess.run(cli + ["put", "4"], capture_output=True)
        self.assertEqual(write.returncode, 0)
        read = subprocess.run(cli + ["show"], capture_output=True)
        self.assertEqual(read.stdout, b"4")
"""
    if variant == "other":
        source = source.replace('"stock.py"', '"other.py"')
    if variant == "redirected":
        source = source.replace("capture_output=True", "**options")
    if variant in {"mutated", "escaped", "rebound"}:
        edit = {
            "mutated": "cli[1] = 'other.py'",
            "escaped": "change_command(cli)",
            "rebound": "cli = ['other']",
        }[variant]
        source = source.replace("write = ", edit + "\n        write = ")
    if variant == "dynamic":
        source = source.replace('with_name("stock.py")', "with_name(resolve_entry())")
    if variant == "shadow":
        source = source.replace("from pathlib import Path", "from stub import Path")
    log = "test_restart (test_cli.Checks.test_restart) ... "
    log += "skipped" if variant == "skipped" else "ok"
    outcome = unittest_witness(
        "cli/stock.py",
        "cli/test_cli.py",
        "test_restart",
        source,
        log,
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-m", "unittest", "-v", "test_cli"],
            "closed_input_paths": ["cli/stock.py", "cli/test_cli.py", "other.py"],
        },
    )
    assert outcome == (("cli/stock.py", 2) if variant == "sibling" else None)


@pytest.mark.parametrize(
    "variant",
    ["native", "other", "mutated", "aliased", "escaped", "shadowed", "skipped", "conditional"],
)
def test_temporary_database_helper_must_keep_the_entry_and_both_launches(variant):
    source = """import subprocess, sys, tempfile, unittest
from pathlib import Path
CLI = str(Path(__file__).with_name('rooms.py').resolve())
class Checks(unittest.TestCase):
    def test_calendar(self):
        with tempfile.TemporaryDirectory() as root:
            def run(command, data=None):
                args = [sys.executable, CLI, '--db', root, command]
                if data is not None:
                    args += ['--data', data]
                return subprocess.run(args, capture_output=True)
            self.assertEqual(run('add', 'book').returncode, 0)
            self.assertIn(b'book', run('day').stdout)
"""
    if variant == "other":
        source = source.replace("rooms.py", "other.py")
    if variant in {"mutated", "aliased", "escaped"}:
        edit = {
            "mutated": "args[1] = 'other.py'",
            "aliased": "alias = args",
            "escaped": "alter(args)",
        }[variant]
        source = source.replace("return subprocess", edit + "\n                return subprocess")
    if variant == "shadowed":
        source = source.replace("from pathlib", "import fake as tempfile\nfrom pathlib")
    if variant == "conditional":
        source = source.replace("with tempfile.TemporaryDirectory() as root:", "if enabled:")
    result = unittest_witness(
        "app/rooms.py",
        "app/test_cli.py",
        "test_cli.Checks.test_calendar",
        source,
        "test_calendar (test_cli.Checks.test_calendar) ... "
        + ("skipped" if variant == "skipped" else "ok"),
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-B", "-m", "unittest", "-v", "test_cli"],
            "closed_input_paths": ["app/rooms.py", "app/test_cli.py"],
        },
    )
    assert result == (("app/rooms.py", 2) if variant == "native" else None)


@pytest.mark.parametrize(
    ("runner", "child", "expected"),
    [
        (["-B"], "", 2),
        ([], "'-B', ", 2),
        (["-B"], "'-B', ", 2),
        (["-B", "-c", "print('x')"], "", 0),
        (["-O"], "", 0),
        ([], "'-B', '-m', ", 0),
        ([], "'-B', 'other.py', ", 0),
        ([], "option, ", 0),
    ],
)
def test_bytecode_suppression_preserves_only_the_actual_unittest_and_cli_entry(
    runner, child, expected
):
    source = f"""import subprocess, sys, unittest
from pathlib import Path
ENTRY = Path(__file__).with_name("rooms.py")
class Checks(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, {child}str(ENTRY), *args], capture_output=True)
    def test_commit(self):
        self.assertEqual(self.cli("reserve").returncode, 0)
        self.assertIn(b"saved", self.cli("day").stdout)
"""
    entry = "room/rooms.py"
    test = "room/test_rooms.py"
    result = unittest_witness(
        entry,
        test,
        "test_rooms.Checks.test_commit",
        source,
        "test_commit (test_rooms.Checks.test_commit)\nReopen the schedule. ... ok\n",
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", *runner, "-m", "unittest", "-v"],
            "closed_input_paths": [entry, test],
        },
    )
    assert result == ((entry, expected) if expected else None)


@pytest.mark.parametrize(
    "variant",
    ["native", "shadowed", "redirected", "substitute", "decorated", "overwritten", "no_launch"],
)
def test_unittest_discovery_binds_the_actual_package_entry_inside_a_module_helper(variant):
    source = (
        "import subprocess, sys, unittest\nfrom pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[1]\n"
        "CLI = ROOT / '__main__.py'\nPYTHON = sys.executable\n"
        "def cli(*args):\n"
        "    return subprocess.run([PYTHON, str(CLI), *args], cwd=ROOT, capture_output=True)\n"
        "class Cases(unittest.TestCase):\n"
        "    def invoke(self, *args):\n"
        "        return cli('--db', 'local.db', *args)\n"
        "    def test_reopen(self):\n"
        "        self.assertEqual(self.invoke('save').returncode, 0)\n"
        "        self.assertIn(b'saved', self.invoke('read').stdout)\n"
    )
    if variant == "shadowed":
        source = source.replace("return cli(", "cli = stub\n        return cli(")
    if variant == "redirected":
        source = source.replace(
            "PYTHON = sys.executable", "PYTHON = sys.executable\nPYTHON = 'stub'"
        )
    if variant == "substitute":
        source = source.replace("ROOT / '__main__.py'", "ROOT / 'store.py'")
    if variant == "decorated":
        source = source.replace("def cli(", "@cached\ndef cli(")
    if variant == "overwritten":
        source += "\ncli = stub\n"
    if variant == "no_launch":
        source = source.replace("self.invoke(", "fake(")
    path, entry = "pkg/tests/test_cli.py", "pkg/__main__.py"
    result = unittest_witness(
        entry,
        path,
        "test_cli.Cases.test_reopen",
        source,
        "test_reopen (test_cli.Cases.test_reopen) ... ok\n",
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-m", "unittest", "discover", "-s", "pkg/tests", "-v"],
            "closed_input_paths": [entry, "pkg/store.py", path],
        },
    )
    assert result == ((entry, 2) if variant == "native" else None)


@pytest.mark.parametrize(
    "case",
    [
        "direct",
        "shadowed_path",
        "shadowed_method",
        "substituted_method",
        "conditional",
        "generator",
        "decorated",
        "other_entry",
        "other_target",
        "redirected",
        "no_process",
    ],
)
def test_only_bound_argv_builders_can_establish_cli_restarts(case):
    source = """import subprocess, sys, unittest
from pathlib import Path
BASE = Path(__file__).resolve().parent
ENTRY = str(BASE / "store.py")
class Suite(unittest.TestCase):
    def command(self, action):
        return [sys.executable, "-B", ENTRY, action]
    def cli(self, action):
        return subprocess.run(self.command(action), capture_output=True)
    def test_restart(self):
        self.assertEqual(self.cli("apply").returncode, 0)
        self.assertIn(b"ok", self.cli("report").stdout)
"""
    substitutions = {
        "shadowed_path": ("command(self, action)", "command(self, action, ENTRY='stub.py')"),
        "shadowed_method": ("def cli", "def setUp(self): self.command = fake\n    def cli"),
        "substituted_method": ("def cli", "def command(self, action): return other\n    def cli"),
        "conditional": ("return [", "if action: return stub\n        return ["),
        "generator": ("return [", "yield ["),
        "decorated": ("def command", "@override\n    def command"),
        "other_entry": ('"store.py"', '"another.py"'),
        "other_target": ("self.command(action)", "other.command(action)"),
        "redirected": ("capture_output=True", "executable=other"),
        "no_process": ("subprocess.run(", "fake("),
    }
    if case != "direct":
        source = source.replace(*substitutions[case])
    entry, test = "project/store.py", "project/test_store.py"
    witness = unittest_witness(
        entry,
        test,
        "test_store.Suite.test_restart",
        source,
        "test_restart (test_store.Suite.test_restart) ... ok\n",
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-B", "-m", "unittest", "-v", "test_store"],
            "closed_input_paths": [entry, test],
        },
    )
    assert witness == ((entry, 2) if case == "direct" else None)


def test_initial_cli_design_exposes_reopen_without_claiming_a_filename():
    from zeekagent.modules.agent.internal.verification.behavior_coverage import (
        implementation_contract,
    )

    plan = implementation_contract(
        {
            "acceptance_outcomes": [
                {
                    "requirement": "Save through the CLI.",
                    "kind": "transaction",
                    "persistent": True,
                    "viewports": [],
                },
            ],
        }
    )
    assert plan["outcomes"][0]["native_cli"] == {"entry": None, "minimum_launches_in_same_test": 2}


def test_reviewer_sees_the_same_relaunch_requirement_as_the_command_gate():
    from zeekagent.modules.agent.internal.verification.outcome_coverage import evidence_plan

    check = VerificationCheck.model_validate(
        {
            "name": "acceptance",
            "stage": "review",
            "instructions": "Check the booking.",
            "outcome_requirements": [
                {
                    "id": "criterion:" + "a" * 64,
                    "requirement": "Save the booking.",
                    "kind": "transaction",
                    "persistent": True,
                    "viewport": "any",
                },
                {
                    "id": "criterion:" + "b" * 64,
                    "requirement": "Save in the browser.",
                    "kind": "transaction",
                    "persistent": True,
                    "viewport": "desktop",
                },
            ],
        }
    )
    command, desktop = evidence_plan(check.outcome_requirements, command_entry="task/book.py")
    assert command["native_cli"] == {"entry": "task/book.py", "minimum_launches_in_same_test": 2}
    assert "native_cli" not in desktop
    restart = check.outcome_requirements[0].model_copy(
        update={"kind": "behavior", "requirement": "Rebuild state after restart."}
    )
    assert evidence_plan([restart], planning_cli=True)[0]["native_cli"] == {
        "entry": None,
        "minimum_launches_in_same_test": 2,
    }
    assert "native_cli" not in evidence_plan([restart])[0]


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("verified", "passed"),
        ("not_run", "blocked"),
        ("unit_only", "blocked"),
        ("wrong_entry", "blocked"),
        ("browser", "blocked"),
        ("no_reopen", "blocked"),
        ("deferred", "blocked"),
        ("mocked", "blocked"),
        ("setup_mock", "blocked"),
        ("stand_in", "blocked"),
        ("restart_in_process", "blocked"),
        ("restart_single_launch", "blocked"),
        ("restart_verified", "passed"),
        ("persistence_only", "passed"),
        ("no_cli_assignment", "passed"),
    ],
)
def test_persisted_cli_transaction_requires_the_named_test_and_real_process_calls(case, expected):
    text = "Build the inventory CLI journal.py and check committed balances after restart."
    entry = assigned_cli_entry([AssignedOutcome("input", 0, len(text), text)])
    assert entry == "journal.py"
    behavior = case.startswith("restart_") or case in {"persistence_only", "no_cli_assignment"}
    requirement = "Commit a transfer."
    if case == "restart_in_process":
        requirement = "\u8fdb\u7a0b\u91cd\u542f\u540e\u91cd\u653e\u5e76\u6062\u590d\u72b6\u6001"
    elif behavior and case != "persistence_only":
        requirement = "Restore the balance after a process restart."
    check = VerificationCheck.model_validate(
        {
            "name": "acceptance",
            "stage": "review",
            "instructions": "Check the balance.",
            "outcome_requirements": [
                {
                    "id": "criterion:" + "a" * 64,
                    "requirement": requirement,
                    "kind": "behavior" if behavior else "transaction",
                    "persistent": True,
                    "viewport": "narrow" if case == "browser" else "any",
                }
            ],
        }
    )
    source = (
        "import subprocess, sys, unittest\nfrom pathlib import Path\n"
        'ENTRY = Path(__file__).resolve().parent / "journal.py"\n'
        "class Stock(unittest.TestCase):\n"
        "    def cli(self, action):\n"
        "        return subprocess.run([sys.executable, str(ENTRY), action], capture_output=True)\n"
        "    def test_reopen(self):\n"
        '        self.assertEqual(self.cli("transfer").returncode, 0)\n'
        '        self.assertIn(b"balance", self.cli("balance").stdout)\n'
    )
    if case == "wrong_entry":
        source = source.replace('"journal.py"', '"other.py"')
    if case in {"unit_only", "restart_in_process", "persistence_only", "no_cli_assignment"}:
        source = source.replace('self.cli("transfer").returncode', "0").replace(
            'self.cli("balance").stdout', 'b"balance"'
        )
    if case in {"no_reopen", "restart_single_launch"}:
        source = source.replace('self.cli("balance").stdout', 'b"balance"')
    if case == "deferred":
        source = source.replace(
            'self.assertIn(b"balance", self.cli("balance").stdout)',
            'future_read = lambda: self.cli("balance")',
        )
    if case == "mocked":
        source = source.replace("class Stock", "from unittest.mock import patch\nclass Stock")
        source = source.replace(
            "    def test_reopen", '    @patch("subprocess.run")\n    def test_reopen'
        )
    if case == "setup_mock":
        source = source.replace("class Stock", "from unittest.mock import patch\nclass Stock")
        source = source.replace(
            "    def cli",
            '    def setUp(self):\n        self.enterContext(patch("subprocess.run"))\n    def cli',
        )
    if case == "stand_in":
        source = source.replace(
            "import subprocess, sys, unittest",
            "from unittest.mock import Mock\nimport sys, unittest\nsubprocess = Mock()",
        )
    output = "test_reopen (test_stock.Stock.test_reopen) ... " + (
        "skipped" if case == "not_run" else "ok"
    )
    receipt = {
        "tool": "run_validation",
        "execution_scope": "readonly_snapshot",
        "argv": ["python", "-m", "unittest", "-v"],
        "closed_input_paths": ["test_stock.py", "journal.py"],
    }
    witness = unittest_witness(entry, "test_stock.py", "test_reopen", source, output, receipt)
    item = {
        "criterion_id": check.outcome_requirements[0].id,
        "requirement": requirement,
        "status": "passed",
        "evidence": "The reopened CLI reported the expected balance.",
        "dependency_paths": ["journal.py", "test_stock.py"],
        "process_ids": ["process-1"],
        "scenario": {
            "given": "Ten units in the warehouse.",
            "when": "Transfer and reopen.",
            "then": "The balance is retained.",
            "observed": "Four units remained.",
            "oracle": "Ten minus six is four.",
            "assertions": [
                {
                    "process_id": "process-1",
                    "test_path": "test_stock.py",
                    "test_name": "test_reopen",
                }
            ],
        },
    }
    report = VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "Observed the persisted balance.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": item["dependency_paths"],
            "process_ids": ["process-1"],
            "acceptance_items": [item],
        }
    )
    checked = enforce_behavior_coverage(
        report,
        check,
        {"process-1": receipt},
        command_entry=None if case == "no_cli_assignment" else entry,
        cli_witnesses={("process-1", "test_stock.py", "test_reopen"): witness} if witness else {},
    )
    assert checked.status == expected
