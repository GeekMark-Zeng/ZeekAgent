"""Index immutable text for random-access viewing. Only requested rows cross the API."""

from __future__ import annotations

import codecs
import difflib
import hashlib
import io
import re
import tempfile
import threading
import time
from array import array
from bisect import bisect_right
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from typing import BinaryIO, Literal
from uuid import uuid4

from zeekagent.domain.change_views import (
    ChangeSpan,
    ChangeTextPage,
    ChangeTextRow,
    ChangeView,
    FileChangePreview,
    RowKind,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.contracts.api.line_stats import MAX_MATCHES

PAGE_SIZE = 64
SEGMENT = 2048
CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")
Scope = tuple[str | None, ...]
Opcode = ChangeSpan
Status = Literal["ready", "pending", "unavailable"]


def text_parts(
    stream: io.TextIOWrapper, check: Callable[[], None] | None = None
) -> Iterator[tuple[str, str | None]]:
    """Read bounded chunks and preserve line terminators for comparison."""
    carry = ""
    while chunk := stream.read(64 * 1024):
        if check:
            check()
        chunk = carry + chunk
        carry = "\r" if chunk.endswith("\r") else ""
        if carry:
            chunk = chunk[:-1]
        if CONTROL.search(chunk):
            raise ValueError("Binary content")
        start = 0
        for match in re.finditer(r"\r\n|[\r\n]", chunk):
            yield chunk[start : match.start()], match[0]
            start = match.end()
        if start < len(chunk):
            yield chunk[start:], None
    if carry:
        yield "", carry


class TextSide:
    def __init__(
        self,
        source: BinaryIO,
        stack: ExitStack,
        symbols: dict[bytes, int],
        *,
        source_only: bool = False,
        check: Callable[[], None] | None = None,
    ) -> None:
        self.file = stack.enter_context(tempfile.SpooledTemporaryFile(max_size=256 * 1024))
        self.offsets = array("Q", [0])
        self.starts = array("Q", [0])
        self.keys = array("I")
        self.no_newline = False
        head = source.read(4)
        source.seek(0)
        encoding = (
            "utf-32"
            if head.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE))
            else "utf-16"
            if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
            else "utf-8-sig"
        )
        stream = io.TextIOWrapper(source, encoding=encoding, newline="")
        try:
            digest = hashlib.sha256()
            remainder = ""
            for value, ending in text_parts(stream, check):
                digest.update(value.encode())
                value = remainder + value
                cut = len(value) // SEGMENT * SEGMENT
                for start in range(0, cut, SEGMENT):
                    self.file.write(value[start : start + SEGMENT].encode())
                    self.offsets.append(self.file.tell())
                remainder = value[cut:]
                self.no_newline = ending is None
                if ending is None:
                    continue
                digest.update(ending.encode())
                if remainder or self.starts[-1] == len(self.offsets) - 1:
                    self.file.write(remainder.encode())
                    self.offsets.append(self.file.tell())
                self.starts.append(len(self.offsets) - 1)
                self.keys.append(
                    0 if source_only else symbols.setdefault(digest.digest(), len(symbols))
                )
                digest = hashlib.sha256()
                remainder = ""
            if self.no_newline:
                if remainder:
                    self.file.write(remainder.encode())
                    self.offsets.append(self.file.tell())
                self.starts.append(len(self.offsets) - 1)
                self.keys.append(
                    0 if source_only else symbols.setdefault(digest.digest(), len(symbols))
                )
            elif source_only:
                self.offsets.append(self.file.tell())
                self.starts.append(len(self.offsets) - 1)
                self.keys.append(0)
        finally:
            stream.detach()

    def row(self, index: int, kind: RowKind) -> ChangeTextRow:
        start, end = self.offsets[index : index + 2]
        number = bisect_right(self.starts, index)
        self.file.seek(start)
        return ChangeTextRow(
            number=number,
            kind=kind,
            content=self.file.read(end - start).decode(),
            continuation=index != self.starts[number - 1],
            no_newline=self.no_newline and index == len(self.offsets) - 2,
        )


def compare(left: array[int], right: array[int]) -> list[Opcode] | None:
    start = 0
    end = min(len(left), len(right))
    while start < end and left[start] == right[start]:
        start += 1
    last, other = len(left), len(right)
    while last > start and other > start and left[last - 1] == right[other - 1]:
        last -= 1
        other -= 1
    a, b = left[start:last], right[start:other]
    frequency = Counter(b)
    if sum(frequency[key] for key in a) > MAX_MATCHES:
        return None
    result: list[Opcode] = [("equal", 0, start, 0, start)] if start else []
    for tag, i, j, k, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        result.append((tag, start + i, start + j, start + k, start + n))
    if last < len(left):
        result.append(("equal", last, len(left), other, len(right)))
    return result


class Projection:
    def __init__(self) -> None:
        self.ends = array("Q", [0])
        self.spans: list[tuple[TextSide | None, RowKind, int]] = []

    def add(self, side: TextSide, kind: RowKind, start: int, end: int) -> None:
        length = side.starts[end] - side.starts[start]
        if length:
            self.spans.append((side, kind, side.starts[start]))
            self.ends.append(self.ends[-1] + length)

    def fold(self, count: int) -> None:
        self.spans.append((None, "context", count))
        self.ends.append(self.ends[-1] + 1)

    def change_index(self) -> list[list[int]] | None:
        """Describe paired ranges without copying file contents or scanning unchanged rows."""
        ranges: list[list[int]] = []
        for index, (side, kind, start) in enumerate(self.spans):
            if side is None or kind == "normal":
                continue
            offset = self.ends[index]
            rows = self.ends[index + 1] - offset
            lines = bisect_right(side.starts, start + rows) - bisect_right(side.starts, start)
            if kind == "added" and index and self.spans[index - 1][1] == "removed":
                ranges[-1][2] = rows
                ranges[-1][4] = lines
                continue
            # A highly fragmented document still supports random access via the normal pages.
            if len(ranges) >= 4096:
                return None
            if kind == "removed":
                ranges.append([offset, rows, 0, lines, 0])
            else:
                ranges.append([offset, 0, rows, 0, lines])
        return ranges

    def row(self, index: int) -> ChangeTextRow:
        span = bisect_right(self.ends, index) - 1
        side, kind, start = self.spans[span]
        if side is None:
            return ChangeTextRow(kind="context", number=None, content=f"⋯ {start} ⋯")
        return side.row(start + index - self.ends[span], kind)


class Document:
    def __init__(
        self,
        meta: FileChangePreview,
        left: BinaryIO,
        right: BinaryIO,
        pool: ThreadPoolExecutor,
        native_spans: list[ChangeSpan] | None,
        source_only: bool = False,
        check: Callable[[], None] | None = None,
    ) -> None:
        self.meta = meta
        self.files = ExitStack()
        self.views: dict[str, Projection] = {}
        self.future: Future[list[Opcode] | None] = Future()
        try:
            symbols: dict[bytes, int] = {}
            self.left = TextSide(left, self.files, symbols, check=check)
            self.right = TextSide(right, self.files, symbols, source_only=source_only, check=check)
            for name, side in (("before", self.left), ("after", self.right)):
                projection = Projection()
                projection.add(side, "normal", 0, len(side.keys))
                self.views[name] = projection
            a, b = self.left.keys, self.right.keys
            self.left.keys = self.right.keys = array("I")
            if native_spans and native_spans[-1][2::2] == (len(a), len(b)):
                self.future.set_result(native_spans)
            elif min(len(a), len(b)) > 0 and len(a) + len(b) > 4000:
                self.future = pool.submit(compare, a, b)
            else:
                self.future.set_result(compare(a, b))
        except BaseException:
            self.files.close()
            raise

    def finish(self) -> Status:
        if "diff" in self.views:
            return "ready"
        if not self.future.done():
            return "pending"
        changes = self.future.result()
        if changes is None:
            return "unavailable"
        full, diff = Projection(), Projection()
        for tag, a, b, c, d in changes:
            if tag == "equal":
                full.add(self.right, "normal", c, d)
                first = min(d, c + 3) if a or c else c
                last = d if d == len(self.right.starts) - 1 else max(first, d - 3)
                diff.add(self.right, "normal", c, first)
                if last > first:
                    diff.fold(last - first)
                diff.add(self.right, "normal", last, d)
            else:
                for projection in (full, diff):
                    projection.add(self.left, "removed", a, b)
                    projection.add(self.right, "added", c, d)
        self.views.update(diff=diff, full=full)
        return "ready"

    def page(self, token: str, view: ChangeView, offset: int) -> FileChangePreview:
        status = self.finish()
        projection = self.views.get(view)
        total = projection.ends[-1] if projection else 0
        rows = (
            [projection.row(i) for i in range(offset, min(total, offset + PAGE_SIZE))]
            if projection
            else []
        )
        page = ChangeTextPage(
            document_id=token,
            view=view,
            offset=offset,
            total_rows=total,
            page_size=PAGE_SIZE,
            rows=rows,
            comparison_status=status,
            change_spans=(
                projection.change_index()
                if offset == 0 and view in ("diff", "full") and projection and total > PAGE_SIZE
                else None
            ),
        )
        return self.meta.model_copy(update={"page": page})

    def close(self) -> None:
        self.future.cancel()
        self.files.close()


class ChangeDocuments:
    """Every handle is scoped to its original authorized source and revision."""

    def __init__(self) -> None:
        self.entries: OrderedDict[str, tuple[Scope, Document, float]] = OrderedDict()
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="change-diff")

    def open(
        self,
        scope: Scope,
        view: ChangeView,
        meta: FileChangePreview,
        left: BinaryIO,
        right: BinaryIO,
        native_spans: list[ChangeSpan] | None = None,
        *,
        source_only: bool = False,
        check: Callable[[], None] | None = None,
    ) -> FileChangePreview:
        try:
            doc = Document(meta, left, right, self.pool, native_spans, source_only, check)
        except (UnicodeError, ValueError):
            return meta.model_copy(update={"binary": True, "omitted_reason": "binary"})
        token = uuid4().hex
        with self.lock:
            now = time.monotonic()
            while self.entries:
                oldest = next(iter(self.entries.values()))
                if len(self.entries) < 6 and now - oldest[2] < 900:
                    break
                self.entries.popitem(last=False)[1][1].close()
            self.entries[token] = (scope, doc, now)
            return doc.page(token, view, 0)

    def read(self, scope: Scope, token: str, view: ChangeView, offset: int) -> FileChangePreview:
        with self.lock:
            item = self.entries.get(token)
            if not item or scope != item[0] or time.monotonic() - item[2] >= 900:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The saved comparison expired. Reopen the file.",
                    409,
                )
            self.entries.move_to_end(token)
            self.entries[token] = (scope, item[1], time.monotonic())
            return item[1].page(token, view, offset)

    def close(self) -> None:
        with self.lock:
            for _, doc, _ in self.entries.values():
                doc.close()
            self.entries.clear()
        self.pool.shutdown(wait=True, cancel_futures=True)
