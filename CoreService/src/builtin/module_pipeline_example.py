"""A minimal valid tool-schema example, never installed as a user's module plan."""

from typing import Any

MODULE_PIPELINE_EXAMPLE: dict[str, Any] = {
    "design_summary": "Two independent files share an agreed state interface; no extra framework.",
    "requirements": {"display": "The view displays the state produced by the logic."},
    "modules": [
        {
            "id": "logic",
            "owner_key": "logic_owner",
            "objective": "Produce the next state.",
            "files": ["src/logic.js", "tests/logic.test.cjs"],
            "acceptance_criteria": [
                "nextState() returns the expected state without mutating input."
            ],
            "interface_contract": "nextState(state, action) returns {score: number}.",
            "parallel_notes": "Implement independently against the agreed state interface.",
        },
        {
            "id": "view",
            "owner_key": "view_owner",
            "objective": "Display the supplied state.",
            "files": ["src/view.js", "tests/view.test.cjs"],
            "acceptance_criteria": ["render(state) displays state.score without changing state."],
            "interface_contract": "render({score: number}) displays the score.",
            "parallel_notes": "Use a fixed state fixture; the logic implementation is not "
            "a prerequisite.",
        },
    ],
    "relationships": [
        {
            "id": "state_view",
            "source": "logic",
            "target": "view",
            "kind": "data",
            "contract": "The state returned by nextState() is passed to render().",
        }
    ],
    "scopes": [
        {
            "id": "logic_local",
            "level": "module",
            "module_ids": ["logic"],
            "check": {
                "name": "logic_local",
                "executor": "command",
                "command": {
                    "program": "node",
                    "argv": ["--test", "tests/logic.test.cjs"],
                    "input_paths": ["src/logic.js", "tests/logic.test.cjs"],
                },
                "stage": "test",
                "requires_process": True,
                "instructions": "Execute the owner's focused assertions for nextState() "
                "outputs and input immutability.",
            },
        },
        {
            "id": "view_local",
            "level": "module",
            "module_ids": ["view"],
            "check": {
                "name": "view_local",
                "executor": "command",
                "command": {
                    "program": "node",
                    "argv": ["--test", "tests/view.test.cjs"],
                    "input_paths": ["src/view.js", "tests/view.test.cjs"],
                },
                "stage": "test",
                "requires_process": True,
                "instructions": "Execute the owner's focused render() assertions with a "
                "fixed {score: 7} fixture.",
            },
        },
        {
            "id": "integration",
            "level": "overall",
            "module_ids": ["logic", "view"],
            "requirement_ids": ["display"],
            "relationship_ids": ["state_view"],
            "input_paths": [],
            "check": {
                "name": "integration",
                "executor": "worker",
                "stage": "test",
                "requires_process": True,
                "instructions": "Use run_validation with both accepted modules; pass real "
                "nextState() output to render() and assert the displayed score.",
            },
        },
    ],
}
