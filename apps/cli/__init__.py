"""Command-line entry point for the local core service."""

import argparse
import sys
from pathlib import Path

from zeekagent import __version__


def main() -> None:
    if sys.argv[1:2] == ["provider-runtime"]:
        from zeekagent.cli.provider_runtime_cli import main as runtime_main

        runtime_main(sys.argv[2:])
        return
    if sys.argv[1:2] == ["database"]:
        from zeekagent.cli.database_cli import main as database_main

        database_main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(
        prog="zeekagent",
        description="Run the core service; use 'database --help' for offline maintenance.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--host", help="Loopback bind address.")
    parser.add_argument("--port", type=int, help="Local HTTP port (default: 8765).")
    parser.add_argument("--data-dir", type=Path, help="User data directory (default: ~/.zeek).")
    parser.add_argument("--allowed-origin", action="append", help="Exact local browser origin.")
    arguments = parser.parse_args()

    import uvicorn
    from pydantic import ValidationError

    from zeekagent.config import AppSettings
    from zeekagent.service.api.app import create_app, prepare_service_process

    prepare_service_process()

    try:
        values = AppSettings.from_environment().model_dump()
        for field in ("host", "port", "data_dir"):
            if (value := getattr(arguments, field)) is not None:
                values[field] = value
        if arguments.allowed_origin is not None:
            values["allowed_origins"] = arguments.allowed_origin
        settings = AppSettings.model_validate(values)
    except (ValueError, ValidationError):
        parser.error(
            "Invalid startup configuration. Check the bind address, port, and local origins."
        )
        return
    try:
        uvicorn.run(
            create_app(settings),
            host=settings.host,
            port=settings.port,
            workers=1,
            proxy_headers=False,
            access_log=False,
        )
    except OSError:
        print(
            "The local service could not start. Check the port and data directory.", file=sys.stderr
        )
        raise SystemExit(1) from None
