"""Render public transcript data without executing embedded HTML or model-generated links."""

import html
import json
import re
from dataclasses import dataclass

from pydantic import JsonValue

from zeekagent.domain.exports import ExportDocument, ExportOptions
from zeekagent.domain.resources import ContentBlock, Message


@dataclass(frozen=True)
class RenderedDocument:
    filename: str
    media_type: str
    data: bytes


def selected_messages(document: ExportDocument, options: ExportOptions) -> list[Message]:
    if options.include_subagent_details:
        return document.messages
    main_ids = {item.id for item in document.invocations if item.kind == "main_agent"}
    return [
        message
        for message in document.messages
        if message.invocation_id is None or message.invocation_id in main_ids
    ]


def block_text(block: ContentBlock) -> str:
    if block.type in {"tool_call", "tool_result"}:
        return json.dumps(
            {
                "tool_name": block.tool_name,
                "tool_call_id": block.tool_call_id,
                "text": block.text,
                "data": block.data,
            },
            ensure_ascii=False,
            indent=2,
        )
    return block.text or ""


def fenced(text: str) -> str:
    longest = max((len(match[0]) for match in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def render_document(
    document: ExportDocument, options: ExportOptions, attachment_links: dict[str, str] | None = None
) -> RenderedDocument:
    links = attachment_links or {}
    messages = selected_messages(document, options)
    summaries: list[dict[str, JsonValue]] = [
        {
            "invocation_id": invocation.id,
            "agent_ref": invocation.agent_ref,
            "status": invocation.status,
            "summary": invocation.summary,
        }
        for invocation in document.invocations
        if invocation.kind != "main_agent"
    ]
    if options.format == "json":
        result: dict[str, JsonValue] = {
            "schema_version": document.schema_version,
            "captured_at": document.captured_at.isoformat(),
            "session": document.session.model_dump(mode="json"),
            "messages": [message.model_dump(mode="json") for message in messages],
            "subagent_summaries": [summary for summary in summaries],
            "attachment_links": dict(links),
        }
        if options.include_subagent_details:
            result.update(
                invocations=[item.model_dump(mode="json") for item in document.invocations],
                attempts=[item.model_dump(mode="json") for item in document.attempts],
                operations=[item.model_dump(mode="json") for item in document.operations],
            )
        return RenderedDocument(
            "conversation.json",
            "application/json",
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"),
        )
    parts = []
    if options.format == "html":
        parts.append(
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" '
            "content=\"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'\">"
            f"<title>{html.escape(document.session.title)}</title>"
            "<style>body{max-width:900px;margin:3rem auto;padding:0 1rem;font:16px system-ui}"
            "pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f5f6;padding:1rem}"
            "img{max-width:100%}section{margin:2rem 0}</style></head><body>"
            f"<h1>{html.escape(document.session.title)}</h1>"
            f"<p>Captured: {html.escape(document.captured_at.isoformat())}</p>"
        )
    else:
        parts.extend(
            [
                "# Conversation export",
                fenced(document.session.title),
                f"Captured: {document.captured_at.isoformat()}",
            ]
        )
    for message in messages:
        label = f"{message.role} ({message.status})"
        if options.format == "html":
            parts.append(f"<section><h2>{html.escape(label)}</h2>")
        else:
            parts.append(f"## {label}")
        for block in message.content_blocks:
            if block.type in {"artifact", "image"}:
                target = links.get(block.artifact_id or "")
                label = "Image" if block.type == "image" else "Artifact"
                if target is None:
                    text = f"{label} omitted: {block.artifact_id or 'unavailable'}"
                    parts.append(
                        f"<p>{html.escape(text)}</p>" if options.format == "html" else fenced(text)
                    )
                elif options.format == "html":
                    escaped = html.escape(target, quote=True)
                    parts.append(
                        f'<img src="{escaped}" alt="Image">'
                        if block.type == "image"
                        else f'<a href="{escaped}">Artifact</a>'
                    )
                else:
                    parts.append(
                        f"![Image]({target})" if block.type == "image" else f"[Artifact]({target})"
                    )
            else:
                text = block_text(block)
                if text:
                    if options.format == "html":
                        parts.append(f"<pre>{html.escape(text)}</pre>")
                    else:
                        parts.append(fenced(text))
        if options.format == "html":
            parts.append("</section>")
    if summaries:
        parts.append(
            "<h2>Subagent summaries</h2>" if options.format == "html" else "## Subagent summaries"
        )
        for summary in summaries:
            text = json.dumps(summary, ensure_ascii=False, indent=2)
            parts.append(
                f"<pre>{html.escape(text)}</pre>" if options.format == "html" else fenced(text)
            )
    if options.format == "html":
        parts.append("</body></html>")
        return RenderedDocument(
            "conversation.html", "text/html; charset=utf-8", "\n".join(parts).encode("utf-8")
        )
    return RenderedDocument(
        "conversation.md",
        "text/markdown; charset=utf-8",
        ("\n\n".join(parts) + "\n").encode("utf-8"),
    )
