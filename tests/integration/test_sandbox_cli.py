"""Image downloads occur only through the explicit installation command."""

import json
from types import SimpleNamespace

import pytest

from zeekagent.cli.sandbox_cli import main


@pytest.mark.parametrize("action", ["status", "prepare"])
def test_sandbox_installer_downloads_only_for_explicit_prepare(action, monkeypatch, capsys):
    requested, closed = [], []

    def pull(image):
        requested.append(image)
        return SimpleNamespace(id="sha256:" + "a" * 64, attrs={"Os": "linux"})

    client = SimpleNamespace(images=SimpleNamespace(pull=pull), close=lambda: closed.append(True))
    monkeypatch.setattr("zeekagent.cli.sandbox_cli.connect_engine", lambda _: client)
    monkeypatch.setattr(
        "sys.argv",
        [
            "zeekagent-sandbox",
            action,
            *(["--image", "python:3.12-slim-bookworm"] if action == "prepare" else []),
        ],
    )
    main()
    result = json.loads(capsys.readouterr().out)
    assert closed == [True]
    if action == "prepare":
        assert requested == ["python:3.12-slim-bookworm"]
        assert result["image_id"] == "sha256:" + "a" * 64
        assert result["settings"]["sandbox"]["enabled"] is True
    else:
        assert requested == []
        assert result["status"] == "available" and result["image_downloaded"] is False
