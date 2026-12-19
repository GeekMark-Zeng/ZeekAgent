"""Desktop hosts consume importable public interfaces without starting the service."""

import ast
from importlib import import_module
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "script",
    [
        "studio_core.py",
        "studio_provider_runtime.py",
        "studio_sdk_rebase.py",
        "studio_supervisor.py",
    ],
)
def test_desktop_entrypoint_imports_only_available_public_interfaces(script):
    root = Path(__file__).resolve().parents[2]
    path = root / "apps/desktop/sidecar" / script
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith("zeekagent."):
            continue
        assert node.module is not None
        if node.module.startswith(("zeekagent.adapters.", "zeekagent.service.")):
            assert ".api." in node.module and ".internal." not in node.module, node.module
        module = import_module(node.module)
        for alias in node.names:
            assert hasattr(module, alias.name), f"{node.module}.{alias.name}"
