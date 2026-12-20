"""Correlate owned child launches with complete successful verbose unittest intervals."""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

from zeekagent.domain.unittest_results import passing_unittest_spans

MAX_CHILDREN = 1024
Launches = tuple[tuple[str, str, int], ...]


@dataclass
class LaunchIntervals:
    """Keep only snapshot-relative entries, never a command line or a process argument."""

    root: PureWindowsPath
    active: dict[int, tuple[str, int]] = field(default_factory=dict)
    seen: dict[int, int | None] = field(default_factory=dict)
    ended: set[int] = field(default_factory=set)
    uncertain: set[int] = field(default_factory=set)
    intervals: list[tuple[str, int, int, int]] = field(default_factory=list)
    launches: int = 0
    ambiguous: bool = False

    def started(
        self, pid: int, argv: list[str], cursor: int, *, created: int | None = None
    ) -> None:
        if self.ambiguous or pid in self.uncertain:
            return
        if self.launches >= MAX_CHILDREN:
            self.ambiguous = True
            return
        self.launches += 1
        # Reuse is normal in long jobs. A late or duplicate notification cannot
        # identify another instance without both a prior exit and a later birth.
        if pid in self.seen:
            prior = self.seen[pid]
            if pid not in self.ended or not created or not prior or created <= prior:
                self.uncertain.add(pid)
                self.active.pop(pid, None)
                return
            self.ended.remove(pid)
        self.seen[pid] = created
        pos = 2 if argv[1:2] == ["-B"] else 1
        if len(argv) <= pos or len(argv[pos]) > 4096:
            return
        script = PureWindowsPath(argv[pos])
        if not script.is_absolute() or not script.is_relative_to(self.root):
            return
        entry = script.relative_to(self.root)
        if entry.suffix != ".py" or ".." in entry.parts or ":" in str(entry):
            return
        path = entry.as_posix()
        try:
            path.encode("utf-8")
        except UnicodeError:
            return
        self.active[pid] = (path, cursor)

    def exited(self, pid: int, cursor: int) -> None:
        if pid in self.seen:
            self.ended.add(pid)
        if row := self.active.pop(pid, None):
            self.intervals.append((*row, cursor, pid))

    def resolve(self, stderr: bytes) -> Launches:
        if self.ambiguous or not self.intervals:
            return ()
        spans = sorted(
            (
                (path, start, end)
                for path, start, end, pid in self.intervals
                if pid not in self.uncertain
            ),
            key=lambda row: row[1],
        )
        positions = [start for _, start, _ in spans]
        counts: Counter[tuple[str, str]] = Counter()
        for owner, (left, right) in passing_unittest_spans(stderr).items():
            if len(owner) > 256:
                continue
            for i in range(bisect_left(positions, left), bisect_right(positions, right)):
                path, start, end = spans[i]
                if start <= end <= right:
                    counts[owner, path] += 1
        return tuple((name, path, min(2, count)) for (name, path), count in sorted(counts.items()))
