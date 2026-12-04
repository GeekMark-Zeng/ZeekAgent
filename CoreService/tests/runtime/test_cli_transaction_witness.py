"""An explicitly assigned CLI transaction must be judged through its real entry point."""

import pytest

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.runtime.behavior_coverage import enforce_behavior_coverage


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
    ],
)
def test_persisted_cli_transaction_requires_the_named_test_and_real_process_calls(case, expected):
    from zeekagent.modules.agent.internal.runtime.cli_transaction_evidence import (
        assigned_cli_entry,
        unittest_witness,
    )

    text = "Build the inventory CLI journal.py and check committed balances after restart."
    entry = assigned_cli_entry([AssignedOutcome("input", 0, len(text), text)])
    assert entry == "journal.py"
    check = VerificationCheck.model_validate(
        {
            "name": "acceptance",
            "stage": "review",
            "instructions": "Check the balance.",
            "outcome_requirements": [
                {
                    "id": "criterion:" + "a" * 64,
                    "requirement": "Commit a transfer.",
                    "kind": "transaction",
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
    if case == "unit_only":
        source = source.replace('self.cli("transfer").returncode', "0").replace(
            'self.cli("balance").stdout', 'b"balance"'
        )
    if case == "no_reopen":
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
        "requirement": "Commit a transfer.",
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
        cli_witnesses={("process-1", "test_stock.py", "test_reopen"): witness} if witness else {},
    )
    assert checked.status == expected
