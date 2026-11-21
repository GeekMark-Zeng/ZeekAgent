"""Order effective input by accepted turns and keep interventions outside complete tool groups."""

from zeekagent.domain.resources import Message


def order_context_messages(records: list[Message]) -> list[Message]:
    ranks: dict[tuple[str, str], int] = {}
    keys = []
    anonymous = 0
    last_owned = True
    for message in records:
        if message.turn_id is None:
            if last_owned:
                anonymous += 1
            key = ("unowned", str(anonymous))
        else:
            key = ("turn", message.turn_id)
        last_owned = message.turn_id is not None
        ranks.setdefault(key, len(ranks))
        keys.append(key)
    ordered = [
        message
        for _, message in sorted(zip(keys, records, strict=True), key=lambda pair: ranks[pair[0]])
    ]
    result = []
    index = 0
    while index < len(ordered):
        call = ordered[index]
        result.append(call)
        index += 1
        if call.role != "assistant" or not any(
            block.type == "tool_call" for block in call.content_blocks
        ):
            continue
        last_tool = index - 1
        cursor = index
        while cursor < len(ordered):
            candidate = ordered[cursor]
            if candidate.role not in {"user", "coordinator", "tool"}:
                break
            if candidate.role == "tool":
                if (candidate.turn_id, candidate.invocation_id) != (
                    call.turn_id,
                    call.invocation_id,
                ):
                    break
                last_tool = cursor
            cursor += 1
        if last_tool >= index:
            between = ordered[index : last_tool + 1]
            result.extend(message for message in between if message.role == "tool")
            result.extend(message for message in between if message.role != "tool")
            index = last_tool + 1
    return result
