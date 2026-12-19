"""Exact local origins shared by configuration and request validation."""

import ipaddress
from urllib.parse import urlsplit


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    if "%" in host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_origin(value: str) -> str:
    try:
        origin = urlsplit(value)
        port = origin.port
    except ValueError as exc:
        raise ValueError("An origin must be an exact local HTTP or HTTPS origin.") from exc
    if (
        origin.scheme not in {"http", "https"}
        or not origin.hostname
        or not is_loopback_host(origin.hostname)
        or origin.username is not None
        or origin.password is not None
        or origin.path
        or origin.query
        or origin.fragment
        or (port is not None and not 1 <= port <= 65535)
        or any(character.isspace() for character in value)
    ):
        raise ValueError("An origin must be an exact local HTTP or HTTPS origin.")
    return value
