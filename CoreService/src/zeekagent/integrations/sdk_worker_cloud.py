"""Native cloud authentication in a short-lived process, separate from model execution."""

import base64
import configparser
import importlib
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


def origin(value: str) -> tuple[str, str, int | None]:
    parsed = urlsplit(value)
    port = parsed.port or {"https": 443, "http": 80}.get(parsed.scheme)
    return parsed.scheme, parsed.hostname or "", port


def cloud_headers(parameters: dict[str, Any]) -> dict[str, str]:
    options = parameters["cloud"]
    mode = options["mode"]
    os.environ.update(parameters.get("environment", {}))
    os.environ["HOME"] = parameters["home"]
    os.environ["USERPROFILE"] = parameters["home"]
    if mode.startswith("azure_"):
        return azure_headers(options, parameters.get("credential"))
    if mode.startswith("google_"):
        return google_headers(options, parameters.get("credential"))
    if mode.startswith("aws_"):
        return aws_headers(parameters)
    if mode.startswith("databricks_"):
        return databricks_headers(parameters)
    raise ValueError("Unknown cloud authentication mode.")


def azure_headers(options: dict[str, Any], secret: str | None) -> dict[str, str]:
    sdk = importlib.import_module("azure.identity")
    mode = options["mode"]
    if mode == "azure_cli":
        if options.get("config_path"):
            os.environ["AZURE_CONFIG_DIR"] = options["config_path"]
        credential = sdk.AzureCliCredential(tenant_id=options["tenant_id"], process_timeout=15)
    elif mode == "azure_client_secret":
        credential = sdk.ClientSecretCredential(
            options["tenant_id"],
            options["client_id"],
            secret,
            authority=options.get("authority", "login.microsoftonline.com"),
        )
    else:
        kwargs = {"client_id": options["client_id"]} if options.get("client_id") else {}
        credential = sdk.ManagedIdentityCredential(**kwargs)
    try:
        token = credential.get_token(
            options.get("scope", "https://cognitiveservices.azure.com/.default")
        )
        if not token.token or token.expires_on <= time.time() + 5:
            raise ValueError("Azure returned an expired or empty token.")
        return {"Authorization": "Bearer " + token.token}
    finally:
        credential.close()


def google_headers(options: dict[str, Any], secret: str | None) -> dict[str, str]:
    auth = importlib.import_module("google.auth")
    transport = importlib.import_module("google.auth.transport.requests")
    requests = importlib.import_module("requests")
    scopes = ["https://www.googleapis.com/auth/cloud-platform"]
    with requests.Session() as http:
        http.trust_env = False
        request = transport.Request(session=http)
        if options["mode"] == "google_service_account":
            info = json.loads(secret or "")
            if info.get("token_uri") != "https://oauth2.googleapis.com/token":
                raise ValueError("Service-account token exchange must use Google's OAuth issuer.")
            sdk = importlib.import_module("google.oauth2.service_account")
            credential = sdk.Credentials.from_service_account_info(info, scopes=scopes)
        else:
            if options.get("config_path"):
                os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = options["config_path"]
            credential, _ = auth.default(scopes=scopes, request=request)
        if not credential.valid:
            credential.refresh(request)
        if not credential.valid or not credential.token:
            raise ValueError("Google returned no valid access token.")
        headers: dict[str, str] = {}
        credential.apply(headers)
        return headers


def aws_headers(parameters: dict[str, Any]) -> dict[str, str]:
    options = parameters["cloud"]
    if options["mode"] == "aws_keys":
        sdk = importlib.import_module("botocore.credentials")
        info = json.loads(parameters["credential"])
        credential = sdk.Credentials(
            info["access_key_id"], info["secret_access_key"], info.get("session_token")
        )
    else:
        os.environ["AWS_EC2_METADATA_DISABLED"] = "false"
        if options.get("config_path"):
            os.environ["AWS_CONFIG_FILE"] = options["config_path"]
        if options.get("credentials_path"):
            os.environ["AWS_SHARED_CREDENTIALS_FILE"] = options["credentials_path"]
        session = importlib.import_module("botocore.session").Session(
            profile=options.get("profile")
        )
        credential = session.get_credentials()
        if credential is None:
            raise ValueError("The selected AWS profile has no credentials.")
    frozen = credential.get_frozen_credentials()
    request = importlib.import_module("botocore.awsrequest").AWSRequest(
        method=parameters["method"],
        url=parameters["url"],
        data=base64.b64decode(parameters["body"], validate=True),
        headers=parameters["headers"],
    )
    importlib.import_module("botocore.auth").SigV4Auth(
        frozen, "bedrock", parameters["region"]
    ).add_auth(request)
    return dict(request.headers.items())


def databricks_headers(parameters: dict[str, Any]) -> dict[str, str]:
    sdk = importlib.import_module("databricks.sdk.core")
    options = parameters["cloud"]
    target = parameters["target_base_url"]
    parsed = urlsplit(target)
    host = parsed.scheme + "://" + parsed.netloc

    class ScopedConfig(sdk.Config):  # type: ignore[misc,name-defined]
        @classmethod
        def attributes(cls) -> Any:
            return sdk.Config.attributes()

        def _resolve_host_metadata(self) -> None:
            self.discovery_url = host + "/oidc/.well-known/oauth-authorization-server"

        @property
        def databricks_oidc_endpoints(self) -> Any:
            endpoints = super().databricks_oidc_endpoints
            if endpoints is not None and origin(endpoints.token_endpoint) != origin(host):
                raise ValueError("Databricks OAuth token issuer changed origin.")
            return endpoints

    common = {
        "host": host,
        "disable_async_token_refresh": True,
        "http_timeout_seconds": 15,
        "retry_timeout_seconds": 0,
    }
    if options["mode"] == "databricks_oauth":
        config = ScopedConfig(
            **common,
            auth_type="oauth-m2m",
            client_id=options["client_id"],
            client_secret=parameters["credential"],
            config_file=os.devnull,
        )
    else:
        path = Path(
            options.get("config_path")
            or os.environ.get("DATABRICKS_CONFIG_FILE")
            or "~/.databrickscfg"
        ).expanduser()
        profile = options.get("profile", "DEFAULT")
        ini = configparser.ConfigParser()
        if not ini.read(path, encoding="utf-8") or profile not in ini:
            raise ValueError("The selected Databricks profile is unavailable.")
        configured_host = ini[profile].get("host")
        if configured_host and origin(configured_host) != origin(host):
            raise ValueError("The Databricks profile names a different workspace.")
        config = ScopedConfig(**common, config_file=str(path), profile=profile)
    if origin(config.host) != origin(host):
        raise ValueError("Databricks authentication changed workspace.")
    return dict(config.authenticate())
