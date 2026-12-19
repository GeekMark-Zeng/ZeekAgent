"""Job admission rules built once per supported kind set and evaluated on every claim."""

from functools import lru_cache
from typing import Any

from sqlalchemy import Select, func, select

from zeekagent.adapters.storage.internal.persistence.execution_tables import (
    attempts,
    invocations,
    message_streams,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    MODEL_JOBS,
    coordination_enabled,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.jobs import JobKind


@lru_cache(maxsize=32)
def eligible_jobs(supported: frozenset[JobKind]) -> Select[Any]:
    """Cache SQL shapes only. Even the coordination switch is a live SQL predicate."""
    queued = select(jobs).where(jobs.c.status == "queued", jobs.c.kind.in_(supported))
    if supported.intersection(MODEL_JOBS):
        queued = queued.where(jobs.c.kind.not_in(MODEL_JOBS) | coordination_enabled())
    coordination = ("hyper_coordination", "hyper_review")
    if supported.intersection(coordination):
        other = jobs.alias("active_coordinator").c
        same_goal = (
            select(other.id)
            .where(
                other.kind.in_(coordination),
                other.status.in_(("running", "cancelling")),
                other.payload_json["objective_id"].as_string()
                == jobs.c.payload_json["objective_id"].as_string(),
            )
            .correlate(jobs)
            .exists()
        )
        queued = queued.where(jobs.c.kind.not_in(coordination) | ~same_goal)
    if "hyper_conversation" in supported:
        earlier = jobs.alias("earlier_chat_turn").c
        same_chat = (
            select(earlier.id)
            .where(
                earlier.kind == "hyper_conversation",
                earlier.ordinal < jobs.c.ordinal,
                earlier.status.in_(("queued", "running", "cancelling")),
                earlier.payload_json["conversation_id"].as_string()
                == jobs.c.payload_json["conversation_id"].as_string(),
            )
            .correlate(jobs)
            .exists()
        )
        queued = queued.where((jobs.c.kind != "hyper_conversation") | ~same_chat)
    if "session_title" in supported:
        # Spare slots allow overlap after the first claim. With one slot, only
        # a completed main output stream (not a private intent call) releases priority.
        limits = jobs.c.payload_json["configuration"]["limits"]
        single_model_slot = func.coalesce(limits["concurrent_model_requests"].as_integer(), 10) <= 1
        first_run_has_priority = (
            select(runs.c.id)
            .where(
                runs.c.id == jobs.c.run_id,
                (runs.c.status == "queued")
                | (single_model_slot & runs.c.status.in_(["running", "cancelling"])),
            )
            .correlate(jobs)
            .exists()
        )
        main_output_completed = (
            select(attempts.c.id)
            .join(message_streams, message_streams.c.attempt_id == attempts.c.id)
            .join(invocations, invocations.c.id == attempts.c.invocation_id)
            .where(
                attempts.c.run_id == jobs.c.run_id,
                attempts.c.kind == "model",
                attempts.c.status == "succeeded",
                invocations.c.parent_id.is_(None),
            )
            .exists()
        )
        queued = queued.where(
            (jobs.c.kind != "session_title") | ~first_run_has_priority | main_output_completed
        )
    return queued
