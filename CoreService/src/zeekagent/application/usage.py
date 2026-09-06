"""Aggregate deduplicated usage without representing missing data as zero."""

from zeekagent.domain.runs import Usage


def aggregate_usage(items: list[Usage]) -> Usage:
    if not items:
        return Usage()

    def tokens(field: str) -> int | None:
        values = [getattr(item, field) for item in items]
        return sum(values) if all(value is not None for value in values) else None

    currencies = {item.currency for item in items}
    cost_known = (
        all(item.cost_amount is not None for item in items)
        and len(currencies) == 1
        and None not in currencies
    )
    return Usage(
        input_tokens=tokens("input_tokens"),
        output_tokens=tokens("output_tokens"),
        total_tokens=tokens("total_tokens"),
        cost_amount=sum(item.cost_amount or 0 for item in items) if cost_known else None,
        currency=next(iter(currencies)) if cost_known else None,
        estimated=any(item.estimated for item in items),
        source="unavailable"
        if any(item.source == "unavailable" for item in items)
        else (
            "local_estimate"
            if any(item.source == "local_estimate" for item in items)
            else "provider"
        ),
    )
