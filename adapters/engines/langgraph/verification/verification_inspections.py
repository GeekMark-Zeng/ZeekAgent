"""Bind managed source-only judgments to content exposed to the reporting invocation."""

import asyncio
import io
import json
from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_evidence
from zeekagent.adapters.engines.runtime.verification.review_sources import visible_tool_messages
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.verification import VerificationReport, inspection_key
from zeekagent.ports.api.blob_identity import content_digest
from zeekagent.ports.api.snapshots import BlobReader
from zeekagent.verification.direct_intent import literal_document
from zeekagent.verification.verification_recovery import SOURCE_INSPECTION_TOOLS

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def artifact_patch_paths(
    pages: dict[int, str], artifact: tuple[str, str, int], snapshot: dict[str, Any]
) -> list[str]:
    parts, end = [], 0
    for offset, page in sorted(pages.items()):
        if offset > end:
            return []
        if offset + len(page) > end:
            parts.append(page[end - offset :])
            end = offset + len(page)
    if end != artifact[2]:
        return []
    body = "".join(parts)
    if content_digest(body.encode("utf-8")) != artifact[1]:
        return []
    return review_evidence(json.loads(body), snapshot)[0]


def inspected_paths(
    blocks: Iterable[ContentBlock],
    wanted: set[str],
    manifest: FileManifest,
    blobs: BlobReader,
    snapshot: dict[str, Any],
    artifact: tuple[str, str, int] | None,
) -> set[str]:
    entries = {entry.path: entry for entry in manifest.files if entry.path in wanted}
    covered: set[str] = set()
    excerpts: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    pages: dict[int, str] = {}
    for block in blocks:
        if (
            block.type != "tool_result"
            or block.tool_name not in SOURCE_INSPECTION_TOOLS
            or not isinstance(block.data, dict)
            or block.data.get("status") != "success"
            or not block.text
        ):
            continue
        try:
            result = json.loads(block.text)
        except ValueError:
            continue
        if not isinstance(result, dict):
            continue
        if block.tool_name == "read_file":
            path = result.get("path")
            entry = entries.get(path) if isinstance(path, str) else None
            if entry is None or result.get("digest") != entry.digest:
                continue
            if result.get("encoding") == "base64":
                has_content = bool(result.get("content")) or entry.byte_length == 0
            else:
                has_content = bool(result.get("text")) or result.get("total_lines") == 0
            if has_content:
                covered.add(entry.path)
        elif block.tool_name == "search_content":
            for match in result.get("matches", []):
                if (
                    isinstance(match, dict)
                    and match.get("path") in entries
                    and type(match.get("line_number")) is int
                    and match.get("text")
                ):
                    excerpts[match["path"]][match["line_number"]].append(match)
        elif artifact and (
            (result.get("artifact_id"), result.get("digest"), result.get("total_chars")) == artifact
            and type(result.get("offset")) is int
            and isinstance(result.get("text"), str)
            and 0 <= result["offset"] < result["offset"] + len(result["text"]) <= artifact[2]
        ):
            offset = result["offset"]
            if len(result["text"]) > len(pages.get(offset, "")):
                pages[offset] = result["text"]
    if pages and artifact:
        covered.update(artifact_patch_paths(pages, artifact, snapshot))
    for path in excerpts.keys() - covered:
        entry = entries[path]
        data = blobs.read(entry.digest, entry.byte_length)
        try:
            lines = io.StringIO(data.decode("utf-8-sig"))
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(lines, 1):
            text = line.removesuffix("\n").removesuffix("\r")
            if any(
                text.startswith(match["text"])
                if match.get("line_truncated")
                else text == match["text"]
                for match in excerpts[path].get(number, [])
            ):
                covered.add(path)
                break
    return covered


def _check_document(
    report: VerificationReport, literal: tuple[str, str, str], manifest: FileManifest | None
) -> VerificationReport:
    requirement, path, text = literal
    target = (
        next((item for item in manifest.files if item.path == path), None) if manifest else None
    )
    if not target or not any(
        item.requirement == requirement and path in item.dependency_paths
        for item in report.acceptance_items
    ):
        reason = f"Verify the requested text in the current {path} and cite that file."
        status = "blocked"
    elif any(
        target.digest == content_digest((text + end).encode(encoding))
        for encoding in ("utf-8", "utf-8-sig")
        for end in ("", "\n", "\r\n")
    ):
        return report
    else:
        reason = f"The saved text in {path} does not match the literal in the original request."
        status = "failed"
    updates: dict[str, Any] = {"status": status, "evidence": reason}
    affected = report.affected_paths
    if status == "failed":
        updates["failure_origin"] = "product"
        if path not in affected and len(affected) < 256:
            affected = [path, *affected]
    items = [
        item.model_copy(update=updates) if item.requirement == requirement else item
        for item in report.acceptance_items
    ]
    return report.model_copy(
        update={
            "status": status,
            "summary": reason,
            "user_answer": None,
            "affected_paths": affected,
            "acceptance_items": items,
            "findings": [reason, *report.findings]
            if len(report.findings) < 64
            else report.findings,
        }
    )


async def verify_inspections(
    parent: "FileToolMiddleware",
    report: VerificationReport,
    invocation_id: str,
    snapshot: dict[str, Any],
    *,
    manifest: FileManifest | None = None,
    inline_paths: tuple[str, ...] | list[str] = (),
    artifact: tuple[str, str, int] | None = None,
    inspect_execution_sources: bool = False,
    intent: dict[str, Any] | None = None,
) -> tuple[VerificationReport, dict[str, list[str]]]:
    literal = literal_document(intent) if report.status == "passed" else None
    if literal and not parent.configuration.single_agent:
        literal = None
    if not literal and not getattr(parent.run, "execution_limit", None):
        return report, {}
    if literal:
        if manifest is None and parent.mutations is not None:
            reference = await PipelineSnapshots(parent).manifest_reference(snapshot)
            manifest = await asyncio.to_thread(
                parent.mutations.writes.store.read_manifest, reference
            )
        report = _check_document(report, literal, manifest)
        if report.status != "passed":
            return report, {}
        inspect_execution_sources = True
    claims = [
        i
        for i in report.acceptance_items
        if i.status == "passed" and (i.evidence_kind == "inspection" or inspect_execution_sources)
    ]
    if not claims:
        return report, {}
    covered = set(inline_paths)
    remaining = {p for item in claims for p in item.dependency_paths} - covered
    if remaining and parent.mutations is not None:
        messages = await visible_tool_messages(
            parent.journal.database,
            parent.run.session_id,
            invocation_id,
            set(SOURCE_INSPECTION_TOOLS),
        )
        if messages:
            store = parent.mutations.writes.store
            if manifest is None:
                reference = await PipelineSnapshots(parent).manifest_reference(snapshot)
                manifest = await asyncio.to_thread(store.read_manifest, reference)
            blocks = (block for message in messages for block in message.content_blocks)
            covered.update(
                await asyncio.to_thread(
                    inspected_paths, blocks, remaining, manifest, store.blobs, snapshot, artifact
                )
            )
    proofs, items, gaps = {}, [], []
    for item in report.acceptance_items:
        if item.status == "passed" and (
            item.evidence_kind == "inspection" or inspect_execution_sources
        ):
            paths = sorted(set(item.dependency_paths))
            missing = [path for path in paths if path not in covered]
            if paths and not missing:
                proofs[inspection_key(item.requirement, item.evidence)] = paths
            else:
                reason = (
                    "Inspect current file content for " + ", ".join(missing)
                    if missing
                    else "Cite the inspected file paths"
                ) + " before claiming this item."
                gaps.append(reason)
                item = item.model_copy(update={"status": "blocked", "evidence": reason[:4096]})
        items.append(item)
    if gaps:
        report = report.model_copy(
            update={
                "status": "blocked" if report.status == "passed" else report.status,
                "acceptance_items": items,
                "user_answer": None,
                "summary": (" ".join(dict.fromkeys(gaps)) + "\n" + report.summary)[:32768],
            }
        )
    return report, proofs
