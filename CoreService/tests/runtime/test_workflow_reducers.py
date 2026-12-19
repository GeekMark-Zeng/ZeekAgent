"""Native graph channels merge deterministically and reject conflicting updates."""

from typing import Annotated, TypedDict

import pytest
from langgraph.errors import InvalidUpdateError
from langgraph.graph import END, START, StateGraph

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.agent.internal.workflows.workflow_reducers import (
    merge_disjoint,
    unique_by_id,
)


class Reports(TypedDict):
    reports: Annotated[dict, merge_disjoint]


async def test_native_parallel_reducer_retains_initial_and_branch_state():
    graph = StateGraph(Reports)
    graph.add_node("first", lambda state: {"reports": {"first": "A"}})
    graph.add_node("second", lambda state: {"reports": {"second": "B"}})
    graph.add_edge(START, "first")
    graph.add_edge(START, "second")
    graph.add_edge(["first", "second"], END)
    result = await graph.compile().ainvoke({"reports": {"initial": "retained"}})
    assert result == {"reports": {"initial": "retained", "first": "A", "second": "B"}}


def test_same_key_is_idempotent_but_new_value_cannot_overwrite_prior_iteration():
    prior = {"item": {"value": 1}}
    assert merge_disjoint(prior, prior) == prior
    with pytest.raises(ServiceError):
        merge_disjoint(prior, {"item": {"value": 2}})
    assert prior == {"item": {"value": 1}}


def test_unique_records_are_sorted_and_accumulate_without_mutating_inputs():
    prior = [{"id": "b", "value": 2}]
    added = [{"id": "a", "value": 1}, {"id": "b", "value": 2}]
    assert unique_by_id(prior, added) == [{"id": "a", "value": 1}, {"id": "b", "value": 2}]
    assert prior == [{"id": "b", "value": 2}]
    with pytest.raises(ServiceError):
        unique_by_id(prior, [{"id": "b", "value": 3}])


@pytest.mark.parametrize("record", [{"other": "missing"}, {"id": None}, {"id": True}, {"id": []}])
def test_unique_reducer_rejects_unstable_identifiers(record):
    with pytest.raises(ServiceError):
        unique_by_id([], [record])


class ReplaceState(TypedDict):
    value: str


async def test_native_replace_channel_rejects_multiple_writers_in_one_step():
    graph = StateGraph(ReplaceState)
    graph.add_node("first", lambda state: {"value": "A"})
    graph.add_node("second", lambda state: {"value": "B"})
    graph.add_edge(START, "first")
    graph.add_edge(START, "second")
    with pytest.raises(InvalidUpdateError):
        await graph.compile().ainvoke({"value": "initial"})
