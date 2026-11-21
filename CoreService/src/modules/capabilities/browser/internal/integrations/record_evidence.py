"""Correlate a saved HTTP resource with the fresh read used by a browser assertion."""

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, urljoin, urlsplit


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def mounted_location(header: str, request: str, port: int, mount: str) -> str | None:
    if (
        not header
        or len(header) > 4096
        or "\\" in header
        or any(not 33 <= ord(c) < 127 for c in header)
    ):
        return None
    try:
        url = urlsplit(urljoin(f"http://127.0.0.1:{port}{request}", header))
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or (url.port or 80) != port
            or url.username is not None
            or url.password is not None
            or not (url.path == mount or url.path.startswith(mount + "/"))
        ):
            return None
    except ValueError:
        return None
    return url.path + ("?" + url.query if url.query else "")


def observed_body(body: bytes, media: str, wanted: set[str]) -> tuple[set[str], str | None]:
    """Extract only asserted values and the returned record identifier from a single response."""
    if not body or not wanted:
        return set(), None
    kind = media.partition(";")[0].strip().lower()
    identifier = None
    try:
        if kind == "application/json" or kind.endswith("+json"):
            value = json.loads(body)
            if isinstance(value, dict):
                key = value.get("record_id", value.get("id"))
                if type(key) in (int, str) and 0 < len(str(key)) <= 512:
                    identifier = str(key)
            nodes = [value]
        elif kind == "application/x-www-form-urlencoded":
            nodes = [
                v for _, v in parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=8192)
            ]
        elif kind == "text/plain":
            nodes = [body.decode()]
        else:
            return set(), None
    except (ValueError, UnicodeError, RecursionError):
        return set(), None
    found: set[str] = set()
    while nodes and found != wanted:
        node = nodes.pop()
        if isinstance(node, dict):
            nodes.extend(node.values())
        elif isinstance(node, list):
            nodes.extend(node)
        elif isinstance(node, (str, int, float)):
            value = node if isinstance(node, str) else json.dumps(node)
            if value in wanted:
                found.add(value)
    return found, identifier


@dataclass(frozen=True, slots=True)
class RecordObservation:
    sent: set[str]
    received: set[str]
    expected_resource: str | None
    response_id: str | None

    def matches(self, reopened: "RecordObservation", path_digest: str) -> bool:
        if self.expected_resource != path_digest:
            return False
        return not (
            self.response_id and reopened.response_id and self.response_id != reopened.response_id
        )


def observe_record(
    method: str,
    path: str,
    request_body: bytes,
    media: str,
    response_body: bytes,
    response_media: str,
    location: str | None,
    wanted: set[str],
) -> RecordObservation:
    sent, submitted_id = observed_body(request_body, media, wanted)
    received, identifier = observed_body(response_body, response_media, wanted)
    resource = location
    if method in {"PUT", "PATCH"}:
        resource = location or path
        if submitted_id is not None and identifier is not None and submitted_id != identifier:
            resource = None
        identifier = identifier or submitted_id
    elif method == "POST" and resource is None and identifier is not None:
        resource = urlsplit(path).path.rstrip("/") + "/" + quote(identifier, safe="")
    return RecordObservation(
        sent,
        received,
        digest(resource.encode()) if resource else None,
        digest(identifier.encode()) if identifier is not None else None,
    )
