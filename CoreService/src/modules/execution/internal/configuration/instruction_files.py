"""Load AGENTS documents only for the paths to which their directories apply."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import sha256_hex
from zeekagent.modules.capabilities.files.api.atomic_file import (
    MAX_CONFIG_BYTES,
    bytes_digest,
)
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl


@dataclass(frozen=True)
class InstructionDocument:
    id: str
    path: str
    scope_path: str | None
    digest: str
    content: str


def load_instruction_document(
    root: Path, relative: str, scope_path: str | None
) -> InstructionDocument | None:
    if not root.exists():
        return None
    reader = ReadOnlyFiles(root, max_file_bytes=MAX_CONFIG_BYTES)
    path = reader.target(relative)
    if not path.exists():
        return None
    if path.stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Instruction documents cannot share inodes.", 403
        )
    data = reader.bytes(relative, CaptureControl(10))
    if reader.target(relative).stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The instruction source identity changed.", 403
        )
    try:
        content = data.decode("utf-8-sig")
    except UnicodeError:
        raise ServiceError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE, "AGENTS.md must be readable UTF-8 text.", 415
        ) from None
    return InstructionDocument(
        "instructions_" + sha256_hex({"path": str(path)})[:32],
        str(path),
        scope_path,
        bytes_digest(data),
        content,
    )


def scoped_instructions(
    working_copy: Path,
    paths: list[str],
    *,
    user_roots: list[Path] | None = None,
    max_total_bytes: int = 4 * 1024 * 1024,
) -> list[InstructionDocument]:
    if max_total_bytes < 1:
        raise ValueError("Instruction input requires a positive byte budget.")
    reader = ReadOnlyFiles(working_copy)
    ancestors = {""}
    for relative in paths:
        target = reader.target(relative)
        parts = PurePosixPath(relative).parts
        directories = parts if target.is_dir() else parts[:-1]
        for length in range(1, len(directories) + 1):
            ancestors.add("/".join(directories[:length]))
    candidates: list[tuple[Path, str, str | None]] = [
        (root, "AGENTS.md", None) for root in user_roots or []
    ]
    candidates.extend(
        (working_copy, prefix + "/AGENTS.md" if prefix else "AGENTS.md", prefix)
        for prefix in sorted(ancestors, key=lambda value: (len(PurePosixPath(value).parts), value))
    )
    documents = []
    seen = set()
    size = 0
    for root, relative, scope in candidates:
        document = load_instruction_document(root, relative, scope)
        if document is None or document.id in seen:
            continue
        size += len(document.content.encode("utf-8"))
        if size > max_total_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "The applicable instruction documents exceed their byte budget.",
                413,
            )
        documents.append(document)
        seen.add(document.id)
    return documents
