"""Use the operator's proxy route without importing ambient credentials or TLS overrides."""

import ipaddress
import urllib.request
from urllib.parse import urlsplit

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError


def provider_proxy(endpoint: str) -> str | None:
    """Resolve once per owned client; target authorization still runs before every request."""
    url = urlsplit(endpoint)
    host = (url.hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return None
    try:
        if ipaddress.ip_address(host).is_loopback:
            return None
    except ValueError:
        pass
    # getproxies includes the Windows Internet Settings registry when no environment
    # override exists. Read only proxy routing, never SDK keys or SSL_CERT_FILE/DIR.
    proxies = urllib.request.getproxies()
    if urllib.request.proxy_bypass(url.netloc):
        return None
    value = proxies.get(url.scheme) or proxies.get("all")
    if not value:
        return None
    if "://" not in value:
        value = "http://" + value
    try:
        proxy = httpx2.URL(value)
        valid = proxy.scheme in {"http", "https"} and bool(proxy.host)
        valid = valid and proxy.path in {"", "/"} and not proxy.query and not proxy.fragment
    except (ValueError, httpx2.InvalidURL):
        valid = False
    if not valid:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The system proxy is invalid. Configure an HTTP or HTTPS proxy "
            "or bypass this endpoint.",
            422,
            details={"reason": "invalid_system_proxy"},
        )
    return value


def provider_transport(endpoint: str) -> httpx2.AsyncHTTPTransport:
    return httpx2.AsyncHTTPTransport(proxy=provider_proxy(endpoint), trust_env=False)
