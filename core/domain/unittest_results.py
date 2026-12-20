"""Unambiguous names and byte positions from the same complete unittest output."""

import re

# A short description may precede the progress dots. Do not absorb a second test title.
_RESULT = re.compile(
    rb"^(test_[^\s.()]{1,2048}) \(([^\s()]{1,8192})\)"
    rb"(?:\r*\n(?!test_[^\s.()]+ \()[^\r\n]{1,1024})?"
    rb"( \.\.\. )([^\r\n]*)\r*$",
    re.MULTILINE,
)


def passing_unittest_spans(stderr: bytes) -> dict[str, tuple[int, int]]:
    """Index unique successes. The offsets delimit unittest's execution marker, not a verdict."""
    seen: set[str] = set()
    passed: dict[str, tuple[int, int]] = {}
    for match in _RESULT.finditer(stderr):
        try:
            method = match[1].decode("utf-8")
            owner = match[2].decode("utf-8")
        except UnicodeDecodeError:
            continue
        parts = owner.split(".")
        if len(parts) < 2 or not method.isidentifier() or not all(p.isidentifier() for p in parts):
            continue
        if parts[-1] == method and len(parts) >= 3:
            full = owner
        elif parts[-1].startswith("test_"):
            # A conflicting method must not be reinterpreted as a legacy class.
            continue
        else:
            # Some unittest versions include only the module and class in parentheses.
            full = f"{owner}.{method}"
        if len(full) > 2048:
            continue
        if full in seen:
            passed.pop(full, None)
            continue
        seen.add(full)
        if match[4] == b"ok":
            passed[full] = match.span(3)
    return passed
