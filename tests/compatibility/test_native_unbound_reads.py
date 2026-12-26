"""Unbound sessions discover authorized external reads separately from workspace tools."""

import json
import os
from types import SimpleNamespace

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_external_files import decide
from tests.compatibility.test_native_responses import responses, wire
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


def test_discovery_offers_only_the_requested_read_and_still_requires_path_approval(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("Approved outside note", encoding="utf-8")
    requests = []

    def answer(n, body):
        requests.append(body)
        if len(requests) == 1:
            return wire(n, tool="search_tools", arguments={"query": "read_file", "load": True})
        if len(requests) == 2:
            return wire(n, tool="read_file", arguments={"path": str(note)})
        return wire(n, text="Done.")

    with local_model(responses(answer)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True, protocol="openai_responses")
        session = begin(
            client, "Read the note.", harness_mode="standard", permission_level="workspace_full"
        )
        path = run_path(session)
        waiting = resource(client, path, FINAL)
        assert waiting["status"] == "waiting_approval", waiting.get("reason")
        first, loaded = requests
        names = {tool["name"] for tool in first["tools"]}
        assert names.isdisjoint({"read_file", "list_directory", "search_content", "search_files"})
        assert {tool["name"] for tool in loaded["tools"]} == names | {"read_file"}
        read = next(tool for tool in loaded["tools"] if tool["name"] == "read_file")
        assert "absolute local path" in read["parameters"]["properties"]["path"]["description"]
        assert "Approved outside note" not in json.dumps(requests)
        (approval,) = waiting["pending_approval_ids"]
        ticket = resource(client, "/approvals/" + approval)
        assert ticket["target"]["path"] == str(note)
        decide(SimpleNamespace(client=client), ticket)
        assert resource(client, path, ("failed", "succeeded"))["status"] == "succeeded"
        assert "Approved outside note" in json.dumps(requests[-1]["input"])


def test_search_does_not_authorize_an_unoffered_read_in_the_same_response(tmp_path):
    note = tmp_path / "note.txt"
    note.write_bytes(b"Unapproved external data.")

    def answer(_):
        search = response(tool="search_tools", name="search", query="read_file", load=True)
        guessed = response(tool="read_file", name="read", path=str(note))
        search["choices"][0]["message"]["tool_calls"].extend(
            guessed["choices"][0]["message"]["tool_calls"]
        )
        return search

    with local_model(route(answer)) as (url, calls), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client, "Inspect a note.", harness_mode="standard", permission_level="workspace_full"
        )
        run = resource(client, run_path(session), FINAL)
        assert run["status"] == "failed" and not run["pending_approval_ids"]
        assert "Unapproved external data." not in json.dumps(calls)
