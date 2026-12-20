"""Check the actual Sim request prefix independently of provider cache decisions."""

import json

import pytest

from tests.integration.test_models import binding, responses_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_sim_test_sets import PATH, SOURCE
from tests.runtime.tool_call_protocols import tool_frames
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("official", [False, True])
async def test_responses_reuses_the_development_prefix_across_edits_and_validations(
    execution, tmp_path, official
):
    runs, driver, *_ = execution
    driver.settings.working_copies.include = [
        "file.txt",
        PATH,
        "ledger/main.py",
        "ledger/README.md",
    ]
    config = tmp_path / "config.yaml"
    definitions = json.loads(config.read_text(encoding="utf-8"))
    provider = binding("openai_responses").provider.model_dump(mode="json")
    provider["model_profiles"][0]["context_window_tokens"] = 128000
    if official:
        provider["base_url"] = "https://api.openai.com/v1"
    provider["model_profiles"][0]["name"] = "gpt-6.1-terra"
    definitions["settings"]["default_model_ref"] = "test/gpt-6.1-terra"
    definitions["providers"]["test"]["definition"] = provider
    config.write_text(json.dumps(definitions), encoding="utf-8")
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    (project / "ledger").mkdir()
    calls = []

    def quick(row):
        return "run", {"test_set": row["test_sets"]["quick"]}

    def edit(row):
        return "edit", {
            "path": PATH,
            "expected_digest": row["revision_ref"],
            "edits": [{"old_text": "1 + 1", "new_text": "2 + 0"}],
        }

    steps = [
        ("read", {"directory": "ledger"}),
        ("write", {"path": "ledger/main.py", "content": "print(1)\n" * 1024}),
        ("write", {"path": PATH, "content": SOURCE}),
        quick,
        ("read", {"path": PATH}),
        edit,
        quick,
        ("write", {"path": "ledger/README.md", "content": "Test the script."}),
    ]

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("text", {})):
            return responses_stream().replace('"Hello"', json.dumps(json.dumps(decision())))
        index = len(calls)
        calls.append(payload)
        if index >= len(steps):
            return responses_stream()
        step = steps[index]
        if callable(step):
            output = next(
                x["output"]
                for x in reversed(payload["input"])
                if x["type"] == "function_call_output"
            )
            step = step(json.loads(output[0]["text"] if isinstance(output, list) else output))
        name, args = step
        frames = tool_frames("openai_responses", name=name, parts=[json.dumps(args)])
        return "".join(frames).replace("call_one", f"call_{index}").replace("fc_one", f"fc_{index}")

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {"type": "text", "text": "Implement the CLI and check benchmark throughput."}
                ]
            },
            harness_mode="sim",
            development_action="new",
        ),
        "test",
    )
    await driver.execute(await runs.claim("test-worker"))
    result = await runs.get(accepted.body["run_id"])
    assert result.status == "succeeded", result.reason
    assert len(calls) == len(steps) + 1
    for earlier, later in zip(calls[1:-1], calls[2:], strict=True):
        # The inventory and usage hints are ephemeral. The complete exchanges preceding
        # them must survive new selectors, log artifacts and changed file revisions.
        end = len(earlier["input"]) - 1
        assert earlier["input"][:end] == later["input"][:end]
        assert earlier["tools"] == later["tools"]

        # A common prefix can be read only if an earlier request wrote its endpoint.
        boundary = earlier["input"][end - 1]
        assert boundary["type"] == "function_call_output"
        if official:
            assert isinstance(boundary["output"], list), (
                "Only the transient final user message is cached"
            )
            assert boundary["output"][-1]["prompt_cache_breakpoint"] == {"mode": "explicit"}
        else:
            assert "prompt_cache_breakpoint" not in json.dumps(earlier)
