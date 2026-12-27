"""Public usage and context observations must distinguish an independent review."""

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import native_client, resource
from tests.compatibility.test_native_acceptance import policy
from tests.compatibility.test_native_acceptance import pytestmark as pytestmark


def test_reopened_run_counts_the_developer_and_the_independent_reviewer_separately(tmp_path):
    run, _, stages = policy(tmp_path)
    assert stages == ["developer"] * 2 + ["reviewer"] * 2
    with native_client(tmp_path / "service") as client:
        report = resource(client, "/runs/" + run["id"] + "/metrics")
    assert_design_schema("RunMetrics", report)
    assert {key: row["requests"] for key, row in report["activity"].items()} == {
        "implementation": 2,
        "verification": 2,
    }
    assert report["requests"] == 4 and report["usage"] == run["usage"]


def test_observed_input_names_the_offered_tools_without_copying_prompts_or_tool_output(tmp_path):
    run, _, _ = policy(tmp_path)
    with native_client(tmp_path / "service") as client:
        contexts = resource(client, "/sessions/" + run["session_id"] + "/contexts")["items"]
    assert len(contexts) == 4
    seen = set()
    for row in contexts:
        (estimate,) = [
            d["details"] for d in row["diagnostics"] if d["code"] == "context_token_estimate"
        ]
        assert estimate["tools_parameter_present"]
        if estimate["activity"] == "verification":
            assert "read_file" in estimate["tool_names"]
            assert "submit_verification" in estimate["tool_names"]
        else:
            assert run["harness_mode"] == "standard"
            assert "read_file" in estimate["tool_names"]
        assert estimate["tool_tokens"] > 0
        assert "signed manifest" not in str(estimate)
        assert "policy.md" not in str(estimate)
        seen.add((estimate["activity"], estimate["tool_result_tokens"] > 0))
    assert seen == {
        (actor, result) for actor in ["implementation", "verification"] for result in [True, False]
    }
