"""Read complete workspace references from short replies to an existing choice."""

import json
import re
from importlib.resources import files

from zeekagent.domain.workspace_profile import label_key

_SYNTAX = json.loads(
    files("zeekagent.resources").joinpath("providers/workspace-choice-syntax.json").read_text(encoding="utf-8")
)
_ORDINAL = re.compile(_SYNTAX["ordinal_pattern"])
_ENGLISH = {name: i for i, name in enumerate(_SYNTAX["english_ordinals"], 1)}
_CHINESE = {name: i for i, name in enumerate(_SYNTAX["chinese_ordinals"], 1)}
_PAIR_POSITIONS: dict[str, int] = _SYNTAX["pair_positions"]


def reference_forms(text: str) -> set[str]:
    body = text.strip().rstrip(_SYNTAX["sentence_endings"]).rstrip()
    lowered = body.lower()
    heads = {body}
    for prefix in _SYNTAX["introductions"]:
        if lowered.startswith(prefix):
            heads.add(body[len(prefix) :].strip())
    heads.update(h[4:].strip() for h in tuple(heads) if h.lower().startswith("the "))
    forms = heads.copy()
    for head in heads:
        lowered = head.lower()
        for ending in _SYNTAX["endings"]:
            if lowered.endswith(ending):
                forms.add(head[: -len(ending)].strip())
    forms.update(
        term[1:-1].strip()
        for term in tuple(forms)
        if len(term) >= 2 and term[0] + term[-1] in _SYNTAX["quotes"]
    )
    forms.discard("")
    return forms


def reserved_position(text: str, count: int) -> int | None:
    if text.isascii() and text.isdecimal():
        return int(text) if len(text) <= len(str(count)) else 0
    if count == 2:
        return _PAIR_POSITIONS.get(label_key(text))
    return None


def described_position(text: str, count: int) -> int | None:
    key = label_key(text)
    if match := _ORDINAL.fullmatch(key):
        word = match[1]
        if word.isascii():
            return reserved_position(word, count)
        return _CHINESE.get(word)
    return _ENGLISH.get(key)
