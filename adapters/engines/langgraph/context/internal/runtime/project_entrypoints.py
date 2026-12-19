"""Read small authorized entry titles as navigation hints, never execution evidence."""

from collections.abc import Awaitable, Callable
from functools import partial
from html.parser import HTMLParser
from typing import Any

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.domain.errors import ServiceError


class EntryTitle(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.active = False
        self.finished = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title" and not self.finished:
            self.active = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self.active:
            self.active = False
            self.finished = True

    def handle_data(self, data: str) -> None:
        if self.active:
            self.parts.append(data)


async def annotate_entry_titles(
    files: ReadOnlyFiles,
    entries: list[dict[str, Any]],
    authorize: Callable[[str, dict[str, Any]], Awaitable[None]],
    control: CaptureControl,
) -> None:
    """Inspect only index.html at the root or in already listed direct child directories."""
    for entry in entries:
        path = entry["path"]
        if entry["kind"] == "directory":
            path += "/index.html"
        elif path.casefold() != "index.html":
            continue
        try:
            control.check()
            await authorize("read_file", {"path": path})
            data = await owned_thread(partial(files.bytes, path, control), control)
            parser = EntryTitle()
            parser.feed(data.decode("utf-8-sig"))
            title = " ".join("".join(parser.parts).split())[:160]
            await authorize("read_file", {"path": path})
            if title:
                entry["index_title"] = title
        except TimeoutError:
            # Optional discovery must not discard previously collected project facts.
            break
        except (OSError, ValueError, ServiceError) as error:
            if isinstance(error, ServiceError) and error.status_code not in {403, 404, 413, 503}:
                raise
