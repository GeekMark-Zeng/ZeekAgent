"""Exact, report-local aliases never replace persisted identity or evidence authorization."""

from collections.abc import Iterable


class LocalReferences:
    def __init__(self, prefix: str, identifiers: Iterable[str]) -> None:
        self.prefix = prefix + ":"
        self.references = {
            f"{self.prefix}{index}": identifier
            for index, identifier in enumerate(sorted(set(identifiers)), 1)
        }
        self.aliases = {value: key for key, value in self.references.items()}

    def resolve(self, value: str) -> str:
        if value in self.references:
            return self.references[value]
        if value.startswith(self.prefix) and value not in self.aliases:
            raise ValueError("Unknown local reference; copy one from the current reference table.")
        return value

    def short(self, value: str) -> str:
        return self.aliases.get(value, value)
