"""Run installed identity SDKs with deterministic HTTP and CLI fixtures only."""

import io
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(
    0, str(Path(__file__).parents[2] / "src/modules/capabilities/models/internal/integrations")
)

import requests
import urllib3

from sdk_worker_cloud import cloud_headers

parameters = json.load(sys.stdin)
calls = []
token_count = 0


def send(session, request, **kwargs):
    global token_count
    parsed = urlsplit(request.url)
    raw_body = request.body.decode() if isinstance(request.body, bytes) else request.body or ""
    body = parse_qs(raw_body)
    calls.append(
        {
            "method": request.method,
            "host": parsed.hostname,
            "path": parsed.path,
            "fields": sorted(body),
            "scope": body.get("scope"),
        }
    )
    if "discovery/instance" in parsed.path:
        data = {
            "tenant_discovery_endpoint": "https://login.microsoftonline.com/test-tenant/v2.0/.well-known/openid-configuration",
            "metadata": [
                {
                    "preferred_network": "login.microsoftonline.com",
                    "preferred_cache": "login.microsoftonline.com",
                    "aliases": ["login.microsoftonline.com"],
                }
            ],
        }
    elif ".well-known" in parsed.path:
        root = parsed.scheme + "://" + parsed.netloc
        if parameters.get("canonicalize_issuer_port"):
            root = parsed.scheme + "://" + parsed.hostname
        endpoint = root + (
            "/test-tenant/oauth2/v2.0/token" if "microsoftonline" in root else "/oidc/v1/token"
        )
        data = {
            "issuer": root,
            "authorization_endpoint": root + "/authorize",
            "token_endpoint": endpoint,
            "jwks_uri": root + "/keys",
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            "response_types_supported": ["code"],
        }
    elif parsed.path.endswith("/token"):
        token_count += 1
        data = {
            "access_token": f"native-token-{token_count}",
            "expires_in": 3600,
            "expires_on": str(int(time.time()) + 3600),
            "token_type": "Bearer",
            "resource": "https://cognitiveservices.azure.com",
        }
    else:
        raise AssertionError("Unexpected identity network target: " + request.url)
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(data).encode()
    response._content_consumed = True
    response.headers["Content-Type"] = "application/json"
    response.raw = urllib3.HTTPResponse(
        body=io.BytesIO(response._content),
        headers=response.headers,
        status=200,
        preload_content=False,
    )
    response.request = request
    response.url = request.url
    return response


requests.Session.send = send
if parameters["cloud"]["mode"] == "azure_cli":
    directory = Path(parameters["home"])
    output = json.dumps(
        {
            "accessToken": "cli-token",
            "expires_on": int(time.time()) + 3600,
            "expiresOn": "2099-01-01 00:00:00.000000",
            "tokenType": "Bearer",
        }
    )
    if os.name == "nt":
        executable = directory / "az.cmd"
        executable.write_text("@echo " + output + "\n", encoding="utf-8")
    else:
        executable = directory / "az"
        executable.write_text("#!/bin/sh\nprintf '%s\\n' '" + output + "'\n", encoding="utf-8")
        executable.chmod(0o755)
    os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")

first = cloud_headers(parameters)
second = cloud_headers(parameters)
print(json.dumps({"first": first, "second": second, "requests": calls}))
