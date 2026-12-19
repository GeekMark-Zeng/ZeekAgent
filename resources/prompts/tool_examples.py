"""Illustrative native tool inputs; resource identities are never execution authority."""

from copy import deepcopy
from typing import Any

from zeekagent.resources.workflows.module_pipeline_example import MODULE_PIPELINE_EXAMPLE

EXAMPLE_DIGEST = "sha256:" + "0" * 64
EXAMPLE_HEAD = "0" * 40

BUILTIN_TOOL_EXAMPLES: dict[str, list[dict[str, Any]]] = {
    "search_tools": [{"query": "read"}, {"query": "read_file", "include_schema": True}],
    "read_file": [
        {"path": "src/example.py"},
        {"path": "src/example.py", "start_line": 1, "max_lines": 80},
        {"path": "assets/icon.png", "encoding": "base64", "offset": 0, "max_bytes": 1024},
    ],
    "list_directory": [{"path": ".", "limit": 100}],
    "search_files": [{"path": ".", "pattern": "**/*.py", "limit": 50}],
    "search_content": [
        {"path": ".", "pattern": "TODO", "limit": 50},
        {"path": "src", "pattern": "TODO|FIXME", "regex": True, "limit": 50},
    ],
    "write_file": [
        {"path": "src/example.py", "content": "print('hello')\n"},
        {
            "path": "src/existing.py",
            "expected_digest": EXAMPLE_DIGEST,
            "content": "value = 42\n",
        },
        {
            "path": "new-module/widget.js",
            "source_path": "templates/widget.js",
            "source_digest": EXAMPLE_DIGEST,
        },
    ],
    "edit_file": [
        {
            "path": "src/example.py",
            "expected_digest": EXAMPLE_DIGEST,
            "edits": [{"old_text": "limit = 10", "new_text": "limit = 20"}],
        }
    ],
    "delete_file": [{"path": "generated/obsolete.txt", "expected_digest": EXAMPLE_DIGEST}],
    "delete_directory": [{"path": "generated/cache"}],
    "git_status": [{"limit": 100}],
    "git_diff": [{}],
    "git_log": [{"limit": 5}],
    "git_commit": [
        {"branch": "main", "expected_head": EXAMPLE_HEAD, "message": "Fix input validation"}
    ],
    "git_push": [{"branch": "main", "expected_head": EXAMPLE_HEAD, "remote": "origin"}],
    "git_pull": [{"branch": "main", "expected_head": EXAMPLE_HEAD, "remote": "origin"}],
    "run_shell": [
        {"command": "node --check src/app.js", "write_paths": []},
    ],
    "run_validation": [
        {"program": "node", "argv": ["--check", "src/app.js"], "input_paths": ["src/app.js"]},
        {
            "program": "node",
            "argv": ["--test", "tests/core.test.js", "tests/page.test.js"],
            "input_paths": [
                "src/core.js",
                "src/page.js",
                "index.html",
                "styles.css",
                "tests/core.test.js",
                "tests/page.test.js",
            ],
        },
    ],
    "get_process": [{"process_id": "process_example", "wait_seconds": 0}],
    "submit_verification": [
        {
            "executor": "main",
            "change_scope": "documentation",
            "reason": "A focused wording correction checked against its authoritative source.",
            "report": {
                "status": "passed",
                "summary": "The changed wording matches the observed source.",
                "findings": [],
                "affected_paths": ["README.md"],
                "dependency_paths": ["README.md", "src/example.py"],
                "process_ids": [],
                "acceptance_items": [
                    {
                        "requirement": "The guide accurately describes the current behavior.",
                        "status": "passed",
                        "evidence": "Compared the changed text with the actual entry point.",
                        "dependency_paths": ["README.md", "src/example.py"],
                        "process_ids": [],
                    }
                ],
            },
        }
    ],
    "run_browser": [
        {
            "entry_path": "game/index.html",
            "input_paths": ["game/index.html", "game/app.js", "game/styles.css"],
            "calls": [
                {"tool": "browser_click", "arguments": {"target": "button#start"}},
                {
                    "tool": "browser_verify_text_visible",
                    "arguments": {"text": "Score"},
                    "requirement": "Game starts",
                },
                {"tool": "browser_take_screenshot", "arguments": {"type": "png"}},
            ],
        }
    ],
    "stop_process": [{"process_id": "process_example"}],
    "read_artifact": [
        {"artifact_id": "artifact_example"},
        {"artifact_id": "artifact_example", "offset": 16000, "max_chars": 2000},
    ],
    "list_handoffs": [{}],
    "report_to_coordinator": [
        {"kind": "result", "summary": "The exported version matches the reader."}
    ],
    "read_handoff": [{"handoff_id": "hgrant_example", "offset": 0, "length": 1024}],
    "web_fetch": [{"url": "https://example.com/"}],
    "web_search": [{"query": "Python pathlib documentation", "max_results": 3}],
    "ask_user": [{"prompt": "Which output format is required?", "options": ["JSON", "CSV"]}],
    "use_skill": [{"name": "builtin:zeek-debugging"}],
    "start_agent_task": [
        {
            "title": "Implement parser",
            "role_brief": "Implement the agreed parsing behavior with focused error cases.",
            "purpose": "implementation",
            "requested_capabilities": ["file_read", "file_edit", "validation"],
            "task": "Implement the agreed parser interface.",
            "acceptance_criteria": ["Valid input parses and malformed input is rejected."],
            "writable_paths": ["src/parser.py", "tests/test_parser.py"],
            "read_paths": [
                {"kind": "subtree", "path": "src"},
                {"kind": "subtree", "path": "tests"},
            ],
        }
    ],
    "get_agent_tasks": [{"limit": 16}, {"after_cursor": 42, "limit": 16}],
    "wait_agent_tasks": [{"after_cursor": 0, "timeout_seconds": 0}],
    "reply_agent_task": [{"task_id": "task_example", "expected_revision": 1, "action": "accept"}],
    "cancel_agent_task": [{"task_id": "task_example", "expected_revision": 1}],
    "send_agent_task_message": [
        {
            "task_id": "task_example",
            "expected_revision": 1,
            "content": "The agreed input remains UTF-8 text.",
            "kind": "clarification",
        }
    ],
    "report_agent_blocked": [
        {
            "message": "The assigned interface omits the error format; "
            "please clarify it before implementation."
        }
    ],
    "remember_memory": [
        {
            "content": "Prefer Python examples.",
            "category": "preference",
            "source_quote": "Please remember that I prefer Python examples.",
        }
    ],
    "configure_module_pipeline": [{"plan": MODULE_PIPELINE_EXAMPLE}],
    "get_module_pipeline": [{}],
    "publish_module_delivery": [
        {
            "module_id": "logic",
            "summary": "Completed the assigned logic module; ready for its registered checks.",
        }
    ],
    "accept_module_delivery": [{"module_id": "logic", "version": 1}],
    "repair_module_deliveries": [
        {
            "module_ids": ["logic"],
            "feedback": "Fix the reported input mutation while preserving the agreed interface.",
        }
    ],
}


def builtin_examples(name: str, fields: set[str]) -> list[dict[str, Any]]:
    """Return fresh examples adapted to the actual permitted tool variant."""
    if name not in BUILTIN_TOOL_EXAMPLES:
        raise ValueError(f"Native tool {name!r} needs reviewed input examples before registration.")
    examples = deepcopy(BUILTIN_TOOL_EXAMPLES[name])
    if name == "write_file" and "source_path" not in fields:
        examples = [example for example in examples if "source_path" not in example]
    if name == "reply_agent_task" and "writable_paths" in fields:
        examples.append(
            {
                "task_id": "task_example",
                "expected_revision": 2,
                "action": "resume",
                "message": "Fix the reported null-input case within your existing owned files.",
            }
        )
    return examples
