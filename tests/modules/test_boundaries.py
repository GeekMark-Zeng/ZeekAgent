"""The module guard rejects coupling without importing any service implementation."""

import json
import tomllib
from pathlib import Path

from tooling.module_boundaries import check_tree


def source(root, relative, text=""):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_public_interface_is_allowed_but_private_implementation_is_not(tmp_path):
    source(tmp_path, "adapters/engines/langgraph/agent/api/run.py", "")
    source(tmp_path, "adapters/engines/langgraph/agent/internal/run.py", "")
    source(
        tmp_path,
        "apps/server/zeekagent/service/internal/start.py",
        "from zeekagent.adapters.engines.langgraph.agent.api.run import execute\n"
        "from zeekagent.adapters.engines.langgraph.agent.internal.run import execute as hidden\n",
    )
    errors = check_tree(tmp_path, {"service": ["agent"], "agent": []})
    assert [(item.line, item.code) for item in errors] == [(2, "private_import")]


def test_relative_import_cannot_escape_into_another_modules_internals(tmp_path):
    source(tmp_path, "adapters/engines/langgraph/agent/internal/run.py")
    source(
        tmp_path,
        "apps/server/zeekagent/service/internal/start.py",
        "from ...adapters.engines.langgraph.agent.internal.run import execute\n",
    )
    assert [item.code for item in check_tree(tmp_path, {"service": ["agent"], "agent": []})] == [
        "private_import"
    ]


def test_declared_edges_still_cannot_form_a_runtime_cycle(tmp_path):
    source(
        tmp_path,
        "adapters/engines/langgraph/agent/api/run.py",
        "from zeekagent.adapters.engines.langgraph.execution.api.call import run\n",
    )
    source(
        tmp_path,
        "adapters/engines/langgraph/execution/api/call.py",
        "from zeekagent.adapters.engines.langgraph.agent.api.run import run\n",
    )
    errors = check_tree(tmp_path, {"agent": ["execution"], "execution": ["agent"]})
    assert [(item.code, item.target) for item in errors] == [
        ("dependency_cycle", "agent -> execution -> agent")
    ]


def test_capability_dependencies_cannot_form_a_runtime_cycle(tmp_path):
    source(
        tmp_path,
        "adapters/filesystem/api/read.py",
        "from zeekagent.adapters.processes.api.run import run\n",
    )
    source(
        tmp_path,
        "adapters/processes/api/run.py",
        "from zeekagent.adapters.filesystem.api.read import read\n",
    )
    errors = check_tree(tmp_path, {"capabilities": []})
    assert [(item.code, item.target) for item in errors] == [
        (
            "dependency_cycle",
            "capabilities.filesystem -> capabilities.processes -> capabilities.filesystem",
        )
    ]


def test_undeclared_capability_dependency_is_rejected(tmp_path):
    source(tmp_path, "adapters/processes/api/run.py")
    source(
        tmp_path,
        "adapters/filesystem/api/read.py",
        "from zeekagent.adapters.processes.api.run import run\n",
    )
    errors = check_tree(
        tmp_path,
        {"capabilities": []},
        capability_rules={"filesystem": [], "processes": []},
    )
    assert [(item.line, item.code) for item in errors] == [(1, "forbidden_capability_dependency")]


def test_type_only_consumer_port_does_not_create_a_runtime_cycle(tmp_path):
    source(
        tmp_path,
        "adapters/engines/langgraph/agent/api/run.py",
        "from zeekagent.adapters.engines.langgraph.execution.api.call import run\n",
    )
    source(
        tmp_path,
        "adapters/engines/langgraph/execution/api/call.py",
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from zeekagent.adapters.engines.langgraph.agent.api.run import Runner\n",
    )
    assert check_tree(tmp_path, {"agent": ["execution"], "execution": []}) == []


def test_dynamic_literal_import_is_checked_too(tmp_path):
    source(tmp_path, "adapters/engines/langgraph/agent/internal/run.py")
    source(
        tmp_path,
        "apps/server/zeekagent/service/api/start.py",
        "from importlib import import_module\n"
        "runner = import_module('zeekagent.adapters.engines.langgraph.agent.internal.run')\n",
    )
    assert [item.code for item in check_tree(tmp_path, {"service": ["agent"], "agent": []})] == [
        "private_import"
    ]


def test_undeclared_dependency_is_reported_with_source_location(tmp_path):
    source(tmp_path, "core/memory/api/query.py")
    source(
        tmp_path,
        "adapters/api/adapter.py",
        "from zeekagent.memory.api.query import read\n",
    )
    errors = check_tree(tmp_path, {"memory": [], "capabilities": []})
    assert [(item.path, item.line, item.code) for item in errors] == [
        ("adapters/api/adapter.py", 1, "forbidden_dependency")
    ]


def test_repository_obeys_declared_module_boundaries():
    root = Path(__file__).resolve().parents[2]
    with (root / "module-boundaries.toml").open("rb") as stream:
        configuration = tomllib.load(stream)
    bridges = json.loads((root / "storage-adapters.json").read_text(encoding="utf-8"))
    assert (
        check_tree(
            root,
            configuration["modules"],
            storage_imports=bridges["imports"],
            capability_rules=configuration["capabilities"],
        )
        == []
    )


def test_new_sql_access_must_not_expand_an_existing_transaction_bridge(tmp_path):
    relative = "adapters/engines/runtime/context/internal/history.py"
    source(tmp_path, relative, "from sqlalchemy import select, insert\n")
    errors = check_tree(
        tmp_path,
        {"context": []},
        storage_imports={relative: ["sqlalchemy:select"]},
    )
    assert [(item.code, item.target) for item in errors] == [
        ("unregistered_storage_adapter", "sqlalchemy:insert,select")
    ]


def test_persisted_domain_types_cannot_depend_on_an_execution_implementation(tmp_path):
    source(tmp_path, "adapters/engines/langgraph/execution/api/policy.py")
    source(
        tmp_path,
        "core/domain/request.py",
        "from zeekagent.adapters.engines.langgraph.execution.api.policy import Policy\n",
    )
    assert [item.code for item in check_tree(tmp_path, {"execution": []})] == [
        "implementation_dependency",
        "foundation_dependency",
    ]


def test_run_kernel_cannot_import_an_execution_framework(tmp_path):
    source(tmp_path, "core/kernel/start.py", "from langgraph.types import Command")
    assert [item.code for item in check_tree(tmp_path, {"agent": []})] == [
        "implementation_dependency"
    ]


def test_run_kernel_cannot_select_a_concrete_harness(tmp_path):
    source(tmp_path, "harnesses/minimal/__init__.py")
    source(tmp_path, "core/kernel/start.py", "from ..harnesses import minimal")
    assert [item.code for item in check_tree(tmp_path, {"agent": []})] == [
        "kernel_engine_dependency"
    ]


def test_harness_cannot_import_the_graph_engine(tmp_path):
    source(tmp_path, "harnesses/minimal/selection.py", "from langchain_core.tools import BaseTool")
    errors = check_tree(tmp_path, {"agent": []})
    assert [item.code for item in errors] == ["implementation_dependency"]


def test_verification_cannot_import_an_agent_middleware(tmp_path):
    source(tmp_path, "adapters/engines/langgraph/agent/middleware.py")
    source(
        tmp_path,
        "core/verification/report.py",
        "from zeekagent.adapters.engines.langgraph.agent.middleware import run",
    )
    errors = check_tree(tmp_path, {"agent": []})
    assert [item.code for item in errors] == ["implementation_dependency"]
