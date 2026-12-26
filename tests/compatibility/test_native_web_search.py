"""Missing search credentials produce a local diagnostic without a network task."""

import json

import yaml

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_runtime import pytestmark as pytestmark


def attempt(tmp_path, enabled):
    turns = []

    def model(body):
        if scope := _scope_request(body):
            return scope
        turns.append(body)
        if len(turns) == 1:
            return response(tool="search_tools", query="web_search", load=True, name="discover")
        if len(turns) == 2 and any(
            v["function"]["name"] == "web_search" for v in body.get("tools", [])
        ):
            return response(tool="web_search", query="synthetic phrase", name="search")
        return response("Done.")

    root = tmp_path / "profile"
    with local_model(route(model)) as (endpoint, observed), native_client(root) as client:
        provider(client, endpoint, tools=True)
        path = root / "config.yaml"
        doc = yaml.safe_load(path.read_text("utf-8"))
        doc.setdefault("settings", {})["search"] = {"enabled": enabled, "provider": "tavily"}
        path.write_text(json.dumps(doc), encoding="utf-8")
        first = begin(client, "Look up the synthetic phrase.", harness_mode="standard")
        run = resource(client, run_path(first), FINAL)
        assert run["status"] == "succeeded" and not run["pending_approval_ids"]
        assert all(
            method == "POST" and url == "/v1/chat/completions" for method, url, _ in observed
        )
        operations = resource(client, run_path(first) + "/operations")["items"]
        assert not any(op["normalized_action"].get("adapter") == "web_search" for op in operations)
        names = {entry["function"]["name"] for entry in turns[1].get("tools", [])}
        result = [
            msg["content"] for msg in turns[-1]["messages"] if msg.get("tool_call_id") == "search"
        ]
        return names, str(result)


def test_search_without_a_key_explains_how_to_configure_the_next_turn(tmp_path):
    names, response_text = attempt(tmp_path, True)
    assert "web_search" in names
    assert "settings.search.credential_ref" in response_text and "search_api_key" in response_text


def test_explicitly_disabled_search_stays_out_of_the_available_tools(tmp_path):
    names, response_text = attempt(tmp_path, False)
    assert "web_search" not in names
    assert "search_api_key" not in response_text
