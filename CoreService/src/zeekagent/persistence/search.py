"""Deterministic English/CJK tokenization for the rebuildable SQLite FTS index."""

import re
import unicodedata


def search_tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    tokens: list[str] = []
    for part in re.findall(
        r"[\u3400-\u4dbf\u4e00-\u9fff]+|[^\W_\u3400-\u4dbf\u4e00-\u9fff]+", normalized
    ):
        if all("\u3400" <= character <= "\u9fff" for character in part):
            tokens.extend(part)
            tokens.extend(part[index : index + 2] for index in range(len(part) - 1))
        else:
            tokens.append(part)
    return list(dict.fromkeys(tokens))


def match_expression(query: str) -> str:
    tokens = search_tokens(query)
    if not tokens:
        raise ValueError("The search query contains no searchable terms.")
    return " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
