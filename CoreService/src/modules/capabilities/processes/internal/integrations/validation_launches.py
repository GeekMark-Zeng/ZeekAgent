"""Correlate owned child launches with complete successful verbose unittest intervals."""

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

# The stderr cursor may be between unittest's title and the progress dots.
_TEST = re.compile(
    rb"^(test_\w+) \(([\w.]+)\)(?:\r*\n(?!test_\w+ \()[^\r\n]{1,1024})?"
    rb"( \.\.\. )([^\r\n]*)\r*$",
    re.MULTILINE,
)
MAX_CHILDREN = 1024
Launches = tuple[tuple[str, str, int], ...]


@dataclass
class LaunchIntervals:
    """Keep only snapshot-relative entries, never a command line or a process argument."""

    root: PureWindowsPath
    active: dict[int, tuple[str, int]] = field(default_factory=dict)
    seen: set[int] = field(default_factory=set)
    intervals: list[tuple[str, int, int]] = field(default_factory=list)
    ambiguous: bool = False

    def started(self, pid: int, argv: list[str], cursor: int) -> None:
        if self.ambiguous:
            return
        if pid in self.seen or len(self.seen) >= MAX_CHILDREN:
            self.ambiguous = True
            return
        self.seen.add(pid)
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
        if row := self.active.pop(pid, None):
            self.intervals.append((*row, cursor))

    def resolve(self, stderr: bytes) -> Launches:
        if self.ambiguous or not self.intervals:
            return ()
        spans = sorted(self.intervals, key=lambda row: row[1])
        positions = [start for _, start, _ in spans]
        methods: Counter[str] = Counter()
        counts: Counter[tuple[str, str]] = Counter()
        for match in _TEST.finditer(stderr):
            if len(match[2]) > 256:
                continue
            method, owner = match[1].decode("ascii"), match[2].decode("ascii")
            if not owner.endswith("." + method):
                continue
            methods[owner] += 1
            if match[4] != b"ok":
                continue
            left, right = match.span(3)
            for i in range(bisect_left(positions, left), bisect_right(positions, right)):
                path, start, end = spans[i]
                if start <= end <= right:
                    counts[owner, path] += 1
        return tuple(
            (name, path, min(2, count))
            for (name, path), count in sorted(counts.items())
            if methods[name] == 1
        )
