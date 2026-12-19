"""Compact navigation labels from existing user messages and published plans."""

import re
import unicodedata
from collections.abc import Sequence

from sqlalchemy import JSON, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.planning_reads import input_decision
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_turns,
    conversations,
    inputs,
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import plan_headings

_ACKNOWLEDGEMENTS = (
    "hi",
    "hello",
    "hey",
    "ok",
    "okay",
    "yes",
    "no",
    "thanks",
    "thank you",
    "go on",
    "continue",
    "please continue",
    "go ahead",
    "got it",
    "why",
    "how",
    "what next",
    "/status",
    "\u4f60\u597d",
    "\u55ef",
    "\u597d",
    "\u597d\u7684",
    "\u8c22\u8c22",
    "\u660e\u767d\u4e86",
    "\u6536\u5230",
    "\u7ee7\u7eed",
    "\u8bf7\u7ee7\u7eed",
    "\u53ef\u4ee5",
    "\u5bf9",
    "\u662f\u7684",
    "\u4e3a\u4ec0\u4e48",
    "\u7136\u540e\u5462",
    "\u5f53\u524d\u8fdb\u5ea6\u5982\u4f55",
)
_END = re.compile(r"[\n!?;\u3002\uff01\uff1f\uff1b]|\.(?=\s|$)")
_TOPIC_PREFIX = re.compile(
    r"^(?:(?:new topic|another question|on another note|\u6362(?:\u4e00)?\u4e2a\u8bdd\u9898|"
    r"\u53e6\u4e00\u4e2a\u95ee\u9898)\s*(?:[,\uFF0C:\uFF1A\u2014-]\s*|$)|"
    r"(?:thanks|thank you|ok(?:ay)?|\u8c22\u8c22|\u597d(?:\u7684)?)\s*[,\uFF0C]\s*)+",
    re.I,
)
_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\|(?<!\S)/)(?:[^\\/\s\"'`<>|\u3002\uff0c\uff1b]+[\\/])*"
    r"([^\\/\s\"'`<>|\u3002\uff0c\uff1b]+)"
)


def short_topic(value: str) -> str:
    parts = (_TOPIC_PREFIX.sub("", part.strip()) for part in _END.split(value.strip()))
    heading = next(
        (part for part in parts if part and part.casefold() not in _ACKNOWLEDGEMENTS), value.strip()
    )
    heading = " ".join(_PATH.sub(r"\1", heading).split())
    budget = 44
    for index, char in enumerate(heading):
        budget -= 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if budget < 0:
            cut = heading[:index].rstrip()
            if char.isascii() and char.isalnum() and heading[index - 1].isalnum() and " " in cut:
                cut = cut.rsplit(" ", 1)[0] or cut
            return cut.rstrip(" ,;\uff0c") + "\u2026"
    return heading


async def current_topics(conn: AsyncConnection, chats: Sequence[str]) -> dict[str, str]:
    if not chats:
        return {}
    c, t, g = conversations.c, conversation_turns.c, objectives.c
    snippet = func.substr(t.body["text"].as_string(), 1, 512)
    meaningful = func.rtrim(func.lower(func.trim(snippet)), " .!?;\u3002\uff01\uff1f\uff1b")
    turn = (
        select(
            func.json_object(
                "text",
                snippet,
                "at",
                t.created_at,
                "goal",
                t.objective_id,
                "status",
                t.status,
                type_=JSON,
            )
        )
        .where(
            t.conversation_id == c.id,
            meaningful.not_in(_ACKNOWLEDGEMENTS),
            ~meaningful.like("/goal%"),
            meaningful != "",
        )
        .order_by(t.position.desc())
        .limit(1)
        .correlate(conversations)
        .scalar_subquery()
    )
    summary = (
        select(plan_headings.c.summary)
        .select_from(
            inputs.join(transitions, input_decision()).join(
                plan_headings, plan_headings.c.id == transitions.c.job_id
            )
        )
        .where(
            inputs.c.objective_id == g.id,
            inputs.c.issuer_kind == "user",
            transitions.c.status == "proposed",
        )
        .order_by(inputs.c.input_revision.desc())
        .limit(1)
        .correlate(objectives)
        .scalar_subquery()
    )
    rows = await conn.execute(
        select(c.id, c.title, g.id, g.created_at, g.title, summary, turn)
        .select_from(conversations.outerjoin(objectives, g.id == c.latest_objective_id))
        .where(c.id.in_(chats))
    )
    labels = {}
    for chat, first_title, goal, created, goal_title, plan, latest in rows:
        value = plan or goal_title or first_title
        if (
            latest
            and (not goal or latest["at"] >= created)
            and not (latest["status"] == "delegated" and latest["goal"] == goal and plan)
        ):
            value = latest["text"]
        labels[chat] = short_topic(value)
    return labels
