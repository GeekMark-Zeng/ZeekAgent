"""Command discovery and offline maintenance do not require the HTTP execution runtime."""

import subprocess
import sys

import pytest

from zeekagent import __version__
from zeekagent.adapters.storage.api.database_schema import UPGRADE_SOURCES
from zeekagent.adapters.storage.api.database_upgrade import SCHEMA_REVISION
from zeekagent.cli import database_cli


def test_non_serving_commands_work_when_the_web_stack_is_absent():
    script = """
import contextlib, importlib.abc, io, sys
class NoServer(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'fastapi', 'uvicorn'}:
            raise ImportError('HTTP runtime unavailable: ' + fullname)

sys.meta_path.insert(0, NoServer())
from zeekagent.cli import main
for arguments in (
    ['--version'], ['--help'], ['database', '--help'], ['provider-runtime', '--help'],
):
    sys.argv = ['zeekagent', *arguments]
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        try:
            main()
        except SystemExit as exc:
            assert exc.code == 0
        else:
            raise AssertionError('Expected a non-serving command to exit.')
    print(output.getvalue().strip().splitlines()[0])
"""
    result = subprocess.run(
        [sys.executable, "-c", script], text=True, capture_output=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    version, service, database, provider = result.stdout.splitlines()
    assert version == __version__
    assert "zeekagent" in service and "database" in database and "provider-runtime" in provider


def test_upgrade_help_matches_the_actual_source_and_target_revisions(capsys):
    with pytest.raises(SystemExit) as exit_status:
        database_cli.main(["--help"])
    assert exit_status.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    sources = sorted(UPGRADE_SOURCES, key=lambda item: int(item.rsplit("-", 1)[1]))
    versions = [int(item.removeprefix("current-")) for item in sources]
    assert versions == list(range(versions[0], versions[-1] + 1))
    assert f"from {sources[0]} through {sources[-1]} to {SCHEMA_REVISION}" in text
