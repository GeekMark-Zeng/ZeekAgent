"""Inputs to catalog selection. No providers, tools, permissions or message objects."""

from dataclasses import dataclass

from zeekagent.domain.harness import HarnessPolicy


@dataclass(frozen=True, slots=True)
class SelectionFacts:
    policy: HarnessPolicy
    available: frozenset[str]
    recent: frozenset[str]
    text: str
    builtin: bool
    local_files: bool
    requires_review: bool
    managed: bool
    needs_delegation: bool
    continuing: bool
    pipeline: bool
    specialist: bool
    skills: bool
    loaded_skills: bool
    readback: bool
    browser: bool
    removal: bool
