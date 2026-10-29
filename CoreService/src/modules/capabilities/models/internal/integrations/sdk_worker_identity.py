"""Short-lived authentication worker that signs request bytes without constructing a model."""

import base64
import importlib
import json
import os
from pathlib import Path
from typing import Any


def sign_oci(parameters: dict[str, Any]) -> dict[str, str]:
    oci = importlib.import_module("oci")
    requests = importlib.import_module("requests")
    options = parameters["options"]
    mode = options["auth_mode"]
    if mode == "profile":
        os.environ["HOME"] = parameters["home"]
        os.environ["USERPROFILE"] = parameters["home"]
    if mode == "profile":
        config = oci.config.from_file(options["config_file"], options["profile"])
        if config.get("security_token_file"):
            token = Path(config["security_token_file"]).read_text(encoding="utf-8").strip()
            private_key = oci.signer.load_private_key_from_file(
                config["key_file"], config.get("pass_phrase")
            )
            signer = oci.auth.signers.SecurityTokenSigner(token, private_key)
        else:
            signer = oci.signer.Signer(
                config["tenancy"],
                config["user"],
                config["fingerprint"],
                config["key_file"],
                pass_phrase=config.get("pass_phrase"),
            )
    else:
        config = json.loads(parameters["credential"])
        if mode == "security_token":
            key = oci.signer.load_private_key(config["private_key"], config.get("pass_phrase"))
            signer = oci.auth.signers.SecurityTokenSigner(config["token"], key)
        else:
            signer = oci.signer.Signer(
                config["tenancy"],
                config["user"],
                config["fingerprint"],
                None,
                pass_phrase=config.get("pass_phrase"),
                private_key_content=config["private_key"],
            )
    prepared = requests.Request(
        parameters["method"],
        parameters["url"],
        data=base64.b64decode(parameters["body"], validate=True),
        headers=parameters["headers"],
    ).prepare()
    signer(prepared)
    allowed = {
        "authorization",
        "date",
        "x-date",
        "x-content-sha256",
        "content-length",
        "content-type",
        "host",
    }
    return {key: value for key, value in prepared.headers.items() if key.lower() in allowed}
