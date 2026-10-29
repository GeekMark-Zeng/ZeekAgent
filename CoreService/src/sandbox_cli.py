"""Explicit installation-time image download and local sandbox diagnostics."""

import argparse
import json

from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.processes.api.container_engine import (
    connect_engine,
    engine_endpoint,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="zeekagent-sandbox", description="Manage local sandbox prerequisites."
    )
    parser.add_argument("action", choices=["status", "prepare"])
    parser.add_argument(
        "--endpoint", help="Explicit local Unix socket or Docker engine named pipe."
    )
    parser.add_argument("--image", help="Image reference to download explicitly with prepare.")
    args = parser.parse_args()
    if args.action == "prepare" and not args.image:
        parser.error(
            "prepare requires --image with an explicitly chosen trusted Python 3.12 Linux image."
        )
    client = None
    try:
        settings = SandboxSettings(endpoint=args.endpoint)
        client = connect_engine(settings)
        if args.action == "prepare":
            # Only this explicit installer action downloads images.
            image = client.images.pull(args.image)
            if image.attrs.get("Os") != "linux":
                raise ValueError("The downloaded image is not a Linux image.")
            print(
                json.dumps(
                    {
                        "image_id": image.id,
                        "settings": {
                            "sandbox": {
                                "enabled": True,
                                "image": image.id,
                                "endpoint": engine_endpoint(settings),
                            }
                        },
                    },
                    indent=2,
                )
            )
        else:
            print(
                json.dumps(
                    {
                        "status": "available",
                        "endpoint": engine_endpoint(settings),
                        "os": "linux",
                        "image_downloaded": False,
                    }
                )
            )
    except Exception:
        parser.exit(
            1,
            "The sandbox prerequisite check failed. Install the sandbox extra, start a local Linux "
            "container engine, and verify the selected endpoint/image.\n",
        )
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    main()
