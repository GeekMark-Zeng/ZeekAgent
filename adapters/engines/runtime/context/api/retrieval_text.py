"""Text matching shared by task history selection and candidate summaries."""

from zeekagent.adapters.storage.api.search import search_tokens


def query_terms(text: str) -> set[str]:
    return {token for token in search_tokens(text) if len(token) > 1 or token.isdigit()}


def excerpt(text: str, query: str, width: int = 1000) -> str:
    if len(text) <= width:
        return text
    words = text.split()
    if len(words) >= 16:
        for period in range(1, min(8, len(words)) + 1):
            if len(words) % period == 0 and all(
                word == words[index % period] for index, word in enumerate(words)
            ):
                return " ".join(words[:period]) + (
                    f" [Repeated {len(words) // period} times in the original text.]"
                )
    normalized = text.casefold()
    terms = sorted(query_terms(query), key=len, reverse=True)
    positions = [normalized.find(term) for term in terms if term in normalized]
    start = max(0, min(positions, default=0) - width // 4)
    return (
        ("[Earlier text omitted] " if start else "")
        + text[start : start + width]
        + (" [Later text omitted]" if start + width < len(text) else "")
    )
