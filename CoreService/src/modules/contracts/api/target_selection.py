"""Host decisions shared by coordination and its persistent directory adapter."""

from typing import Protocol

from zeekagent.domain.hyper_targets import TargetBasis
from zeekagent.domain.hyperagent import HyperWorkspaceSummary


class TargetSelection(Protocol):
    def mentioned(
        self, reference: str, message: str, *, identity: bool, alias: bool = False
    ) -> bool: ...

    def exact(
        self, reference: str, offered: list[HyperWorkspaceSummary]
    ) -> tuple[HyperWorkspaceSummary, TargetBasis] | None: ...

    def answer(
        self, text: str, offered: list[HyperWorkspaceSummary]
    ) -> tuple[HyperWorkspaceSummary, tuple[str, ...]] | None:
        """Return the frozen choice and the aliases the live directory must confirm."""
        ...
