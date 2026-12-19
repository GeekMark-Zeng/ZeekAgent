"""Keep automatic user-scope discovery isolated from the developer's home directory."""

import pytest


@pytest.fixture(autouse=True)
def isolated_user_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEEK_USER_HOME", str(tmp_path / "isolated-home"))
