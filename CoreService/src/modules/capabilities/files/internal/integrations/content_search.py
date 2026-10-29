"""Search only selected regular copy files, with an explicit literal fallback."""

import base64
import io
import json
import stat
from pathlib import PurePosixPath
from typing import Any

from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.api.workspace_capture import identity
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.ripgrep import (
    RipgrepBinary,
    resolve_ripgrep,
    search_batch,
)


def json_text(value: dict[str, Any]) -> str:
    if isinstance(value.get("text"), str):
        return str(value["text"])
    return base64.b64decode(value["bytes"], validate=True).decode("utf-8")


def parse_match(row: dict[str, Any], batch: list[str]) -> tuple[str, int, str]:
    try:
        path = PurePosixPath(json_text(row["path"])).as_posix()
        number = row["line_number"]
        line = json_text(row["lines"]).removesuffix("\n").removesuffix("\r")
        if path not in batch or type(number) is not int or number < 1:
            raise ValueError("Unexpected search coordinates.")
        return path, number, line
    except (TypeError, KeyError, ValueError, AttributeError):
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Ripgrep returned an invalid match record.", 503
        ) from None


class ContentSearch:
    def __init__(self, files: ReadOnlyFiles) -> None:
        self.files = files

    def search(self, request: ContentSearchInput, control: CaptureControl) -> dict[str, Any]:
        return self.execute(request, control, resolve_ripgrep(control))

    def execute(
        self, request: ContentSearchInput, control: CaptureControl, binary: RipgrepBinary | None
    ) -> dict[str, Any]:
        selected = self.files.target(request.path)
        if not selected.exists():
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The search path does not exist.", 404)
        if binary is None and (request.regex or not request.case_sensitive):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Regex and case-insensitive search require ripgrep.",
                503,
            )
        found = self.files.search_files("**", self.files.max_entries, control)
        paths: list[str] = []
        observed: dict[str, tuple[int, ...]] = {}
        skipped_large = 0
        total = 0
        for path in sorted(found["paths"]):
            target = self.files.root / path
            if target != selected and not target.is_relative_to(selected):
                continue
            path.encode("utf-8")
            target = self.files.target(path)
            state = target.lstat()
            if not stat.S_ISREG(state.st_mode):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A search candidate is no longer a regular file.",
                    409,
                )
            if state.st_size > self.files.max_file_bytes:
                skipped_large += 1
                continue
            total += state.st_size
            if total > 128 * 1024 * 1024:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED,
                    "Search input exceeds 128 MiB; select a narrower path.",
                    413,
                )
            observed[path] = identity(state)
            paths.append(path)
        matches: list[dict[str, Any]] = []
        skipped_text: set[str] = set()
        truncated = False
        output_bytes = 0

        def add(path: str, number: int, line: str) -> bool:
            nonlocal truncated, output_bytes
            item = {
                "path": path,
                "line_number": number,
                "text": line[:512],
                "line_truncated": len(line) > 512,
            }
            size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
            if len(matches) >= request.limit or output_bytes + size > 64 * 1024:
                truncated = True
                return False
            output_bytes += size
            matches.append(item)
            return True

        if binary is None:
            for path in paths:
                control.check()
                text = self.read(path, observed[path], control)
                if text is None:
                    skipped_text.add(path)
                    continue
                for number, line in enumerate(io.StringIO(text), 1):
                    control.check()
                    if request.pattern in line and not add(
                        path, number, line.removesuffix("\n").removesuffix("\r")
                    ):
                        break
                if truncated:
                    break
        else:
            for batch in batches(paths) or [[]]:
                budget = request.limit - len(matches) + 1
                rows = search_batch(
                    binary,
                    self.files.root,
                    batch,
                    request.pattern,
                    regex=request.regex,
                    case_sensitive=request.case_sensitive,
                    limit=budget,
                    max_file_bytes=self.files.max_file_bytes,
                    control=control,
                )
                parsed = [parse_match(row, batch) for row in rows]
                cached: dict[str, dict[int, str] | None] = {}
                for path, number, text in parsed:
                    if path not in cached:
                        current = self.read(path, observed[path], control)
                        cached[path] = None
                        if current is not None:
                            wanted = {number for name, number, _ in parsed if name == path}
                            last_line = max(wanted)
                            selected_lines = {}
                            for index, line in enumerate(io.StringIO(current), 1):
                                control.check()
                                if index in wanted:
                                    selected_lines[index] = line.removesuffix("\n").removesuffix(
                                        "\r"
                                    )
                                if index >= last_line:
                                    break
                            cached[path] = selected_lines
                    lines = cached[path]
                    if lines is None:
                        skipped_text.add(path)
                        continue
                    if lines.get(number) != text:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "The matching file changed during search.",
                            409,
                        )
                    if not add(path, number, text):
                        break
                if len(rows) >= budget:
                    truncated = True
                if truncated:
                    break
        self.files.target(request.path)
        diagnostics = (
            []
            if binary
            else ["Ripgrep is unavailable; only case-sensitive literal search is supported."]
        )
        if (
            not request.regex
            and not matches
            and any(
                marker in request.pattern
                for marker in ("|", ".*", "(?:", "(?", r"\b", r"\d", r"\s")
            )
        ):
            diagnostics.append(
                "No literal matches. Regex metacharacters are literal with regex=false; "
                "set regex=true only if a regular expression was intended."
            )
        return {
            "matches": matches,
            "search_mode": "regex" if request.regex else "literal",
            "case_sensitive": request.case_sensitive,
            "truncated": truncated,
            "backend": "ripgrep" if binary else "literal_fallback",
            "binary_source": binary.source if binary else None,
            "diagnostics": diagnostics,
            "skipped_large_files": skipped_large,
            "skipped_non_text_matches": len(skipped_text),
            "max_file_bytes": self.files.max_file_bytes,
            "max_input_bytes": 128 * 1024 * 1024,
            "eligible_files": len(paths),
        }

    def read(self, path: str, expected: tuple[int, ...], control: CaptureControl) -> str | None:
        if identity(self.files.target(path).lstat()) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A candidate file changed during search.", 409
            )
        # The outer worker owns cancellation; each read is bounded to max_file_bytes.
        data = self.files.bytes(path, control)
        if identity(self.files.target(path).lstat()) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A candidate file changed during search.", 409
            )
        try:
            text = data.decode("utf-8-sig")
            return None if "\x00" in text else text
        except UnicodeDecodeError:
            return None


def batches(paths: list[str]) -> list[list[str]]:
    result: list[list[str]] = []
    batch: list[str] = []
    length = 9000  # Reserve room for a maximum-sized expression and fixed flags.
    for path in paths:
        size = 2 * len(path) + 8
        if size + 9000 > 24000:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "A search path exceeds the command size limit.", 413
            )
        if batch and (length + size > 24000 or len(batch) >= 64):
            result.append(batch)
            batch, length = [], 9000
        batch.append(path)
        length += size
    if batch:
        result.append(batch)
    return result
