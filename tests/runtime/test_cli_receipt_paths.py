"""Only fixed argv prefixes from the real entry may witness CLI restart coverage."""

import pytest

from zeekagent.verification.cli_transaction_evidence import unittest_witness


def witness(
    setup="",
    helper="",
    body="",
    *,
    proof=None,
    output="test_booking (test_rooms.Suite.test_booking) ... ok",
):
    source = f"""import subprocess, sys, unittest
from pathlib import Path
ENTRY = str(Path(__file__).resolve().with_name('rooms.py'))

class Suite(unittest.TestCase):
{setup}
{helper}
    def test_booking(self):
{body}
        self.assertEqual(result.returncode, 0)
"""
    return unittest_witness(
        "project/rooms.py",
        "project/test_rooms.py",
        "test_rooms.Suite.test_booking",
        source,
        output,
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-B", "-m", "unittest", "-v", "test_rooms"],
            "closed_input_paths": ["project/rooms.py", "project/test_rooms.py"],
        },
        proof=proof,
    )


def test_resolving_the_test_before_selecting_a_literal_sibling_is_the_same_entry():
    assert witness(body="""        result = subprocess.run([sys.executable, ENTRY, 'day'])""") == (
        "project/rooms.py",
        1,
    )


@pytest.mark.parametrize(
    "suffix, accepted",
    [
        ("args.append(value if cmd == 'day' else str(value))", True),
        ("args.extend(['--date', value])", True),
        ("args.insert(1, value)", False),
        ("args.append(args.pop(1))", False),
        ("args.append(locals()['args'].pop(1))", False),
        ("args.extend([vars()['args'].pop(1)])", False),
        ("args.extend(other(args))", False),
        ("args.append(value); args[1] = value", False),
        ("args.append(value); other = args", False),
        ("args.append((args := [sys.executable, 'other.py']))", False),
        ("args.append(value); args.clear()", False),
    ],
)
def test_local_argv_list_methods_must_preserve_the_fixed_cli_entry(suffix, accepted):
    helper = f"""    def call(self, cmd, value=None):
        args = [sys.executable, '-B', ENTRY, '--db', self.db, cmd]
        if value is not None:
            {suffix}
        return subprocess.run(args, capture_output=True)"""
    value = witness(
        helper=helper,
        body="""        self.call('book', 'example')
        result = self.call('day', '2026-12-19')""",
    )
    assert value == (("project/rooms.py", 2) if accepted else None)


@pytest.mark.parametrize(
    "mutation", ["", "        args.pop()", "        forward(args)", "        args[1]='other.py'"]
)
def test_passive_failure_diagnostic_after_launch_preserves_an_unchanged_command(mutation):
    helper = f"""    def launch(self, command, **kwargs):
        args = [sys.executable, ENTRY, command]
        for k, v in kwargs.items(): args += ['--'+k, str(v)]
{mutation}
        p = subprocess.run(args, capture_output=True)
        self.assertEqual(p.returncode, 0, (args, p.stdout, p.stderr))
        return p"""
    value = witness(
        helper=helper,
        body="""        self.launch('book')
        result = self.launch('day', date='2026-12-19')""",
    )
    assert value == (None if mutation else ("project/rooms.py", 2))


@pytest.mark.parametrize(
    "mutation",
    [
        "",
        "        args.reverse()",
        "        args.append(args.pop(0))",
        "        args.extend([args])",
        "        alias=args",
        "        if cmd: return ['other']",
        "        if (args := ['python', 'other.py']): args += ['--new']",
        "        self.args = fallback",
    ],
)
def test_returned_argv_can_append_options_but_cannot_switch_prefix(mutation):
    helper = f"""    def args(self, cmd, date=None):
        args = [sys.executable, '-B', ENTRY, cmd]
        if date is not None: args += ['--date', date]
        args.append('--json')
{mutation}
        return args"""
    value = witness(
        helper=helper,
        body="""        subprocess.run(self.args('book'))
        result = subprocess.run(self.args('day', '2026-12-19'))""",
    )
    assert value == (None if mutation else ("project/rooms.py", 2))


@pytest.mark.parametrize(
    "loop, accepted",
    [
        (
            "for name, value in options.items(): args += ['--' + name.replace('_', '-'), value]",
            True,
        ),
        ("for args, value in options.items(): args += [value]", False),
        ("for name, value in options.items(): args[1] = value", False),
        ("for name, value in options.items(): args += [change(args)]", False),
        ("for name, value in options.items(): args += [(args := value)]", False),
        ("for name, value in options.items(): args += [value]\n        else: args = []", False),
        ("for name, value in options.items(): args += [value]\n        args.reverse()", False),
    ],
)
def test_cli_command_builder_only_appends_keyword_options_to_a_fixed_prefix(loop, accepted):
    helper = f"""    def cmd(self, op, data=None, **options):
        args = [sys.executable, '-B', ENTRY, '--db', self.db, op]
        if data is not None: args += ['--data', data]
        {loop}
        return args
    def call(self, op, **options):
        return subprocess.run(self.cmd(op, **options), capture_output=True)"""
    value = witness(
        helper=helper,
        body="""        self.call('book', data='example')
        result = self.call('day', date='2026-12-19')""",
    )
    assert value == (("project/rooms.py", 2) if accepted else None)


@pytest.mark.parametrize(
    "change",
    [
        "",
        "        self.base[2]='other.py'",
        "        self.base.clear()",
        "        alias=self.base",
        "        setattr(self,'base',[])",
        "        self.base=['other']",
        "        self.base[:]=[]",
        "        self.__dict__['base']=[]",
        "        self.base += ['x']",
        "        change_options(self)",
        "        second = self",
        "        self.__class__.setUp = other",
    ],
)
def test_direct_launch_with_fixed_unittest_setup_prefix_rejects_mutation_or_escape(change):
    setup = """    def setUp(self):
        self.db = 'db.sqlite'
        self.base = [sys.executable, '-B', ENTRY, '--db', self.db]"""
    body = f"""{change}
        subprocess.run(self.base + ['book'])
        result = subprocess.run(self.base + ['day'])"""
    value = witness(setup=setup, body=body)
    assert value == (None if change else ("project/rooms.py", 2))


def test_custom_attribute_access_cannot_claim_the_literal_in_setup():
    setup = """    def __getattribute__(self, attr):
        if attr == 'base':
            return ['python', 'other.py']
        return super().__getattribute__(attr)
    def setUp(self):
        self.base = [sys.executable, ENTRY]"""
    assert witness(setup=setup, body="        result = subprocess.run(self.base + ['day'])") is None


@pytest.mark.parametrize(
    "suffix,setup,observed,count",
    [
        ("cmd + list(rest)", "", 2, 2),
        ("cmd + list(rest)", "", 1, 1),
        ("cmd + list(rest)", "", 0, 0),
        ("cmd + list(rest)", "list = proxy", 2, 0),
        ("cmd + list(rest)", "rest = replacement", 2, 0),
        ("cmd + list(rest)", "cmd[1] = other", 2, 0),
        ("cmd + list(rest)", "leak(cmd)", 2, 0),
        ("cmd + list(rest)", "cmd += [locals()]", 2, 0),
        ("cmd + list(cmd)", "", 2, 0),
        ("cmd + dynamic(rest)", "", 2, 0),
        ("list(rest) + cmd", "", 2, 0),
        ("cmd + list(rest) if key else []", "", 2, 0),
    ],
)
def test_forwarded_options_preserve_only_the_proven_launch_count(suffix, setup, observed, count):
    from unittest.mock import Mock

    from zeekagent.verification.cli_transaction_evidence import LaunchProof

    helper = f"""    def command(self, action, key=None, *rest):
        cmd = [sys.executable, '-B', ENTRY, action]
        if key is not None: cmd += ['--key', key]
        {setup}
        return {suffix}
    def call(self, action, *args):
        return subprocess.run(self.command(action, None, *args))"""
    proof = Mock(spec=LaunchProof)
    proof.count.return_value = observed
    value = witness(
        helper=helper,
        body="""        self.call('save', '--name', 'x')
        result = self.call('load', '--name', 'x')""",
        proof=proof if observed else None,
    )
    assert value == (("project/rooms.py", count) if count else None)


@pytest.mark.parametrize(
    "owner,extra,admit",
    [
        ("test_rooms.Suite", "", True),
        (
            "test_rooms.Suite.test_booking",
            "\ntest_booking (test_rooms.Suite) ... skipped 'offline'",
            False,
        ),
        (
            "test_rooms.Suite.test_booking",
            "\ntest_booking (test_rooms.Suite.test_booking) ... ok",
            False,
        ),
        ("test_rooms.Suite.test_other", "", False),
        ("test_rooms..Suite.test_booking", "", False),
    ],
)
def test_a_cli_witness_needs_one_unambiguous_passing_execution(owner, extra, admit):
    result = witness(
        body="        result = subprocess.run([sys.executable, ENTRY])",
        output=f"test_booking ({owner})\r\nConfirm stored entry. ... ok{extra}",
    )
    assert result == (("project/rooms.py", 1) if admit else None)


@pytest.mark.parametrize(
    "setup,between",
    [
        ("", "self.launch = replacement"),
        ("", "setattr(self, 'launch', replacement)"),
        ("", "self = replacement"),
        ("", "return"),
        ("", "if self.cached: return"),
        ("    def setUp(self):\n        self.launch = replacement", "pass"),
    ],
)
def test_shadowed_helpers_and_unreachable_assertions_cannot_prove_a_restart(setup, between):
    assert (
        witness(
            setup=setup,
            helper="""    def launch(self):
        return subprocess.run([sys.executable, ENTRY])""",
            body=f"""        self.launch()
        {between}
        result = self.launch()""",
        )
        is None
    )


def test_a_single_observed_launch_cannot_be_inflated_by_two_static_calls():
    from unittest.mock import Mock

    from zeekagent.verification.cli_transaction_evidence import LaunchProof

    proof = Mock(spec=LaunchProof)
    proof.count.return_value = 1
    result = witness(
        body="""        subprocess.run([sys.executable, ENTRY, 'write'])
        result = subprocess.run([sys.executable, ENTRY, 'read'])""",
        proof=proof,
    )
    assert result == ("project/rooms.py", 1)
