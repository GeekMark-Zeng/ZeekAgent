"""Startup check for the bundled Python inside a read-only Windows validation job."""

import os
import sys


def install(root: str) -> None:
    prefix = os.path.normcase(os.path.abspath(root)).rstrip(os.sep) + os.sep

    def check_target(event: str, args: tuple[object, ...]) -> None:
        if event not in ("tempfile.mkdtemp", "tempfile.mkstemp"):
            return
        if not args or not isinstance(args[0], (str, bytes)):
            return
        path = os.path.normcase(os.path.abspath(os.fsdecode(args[0])))
        if path.startswith(prefix) and os.path.isdir(os.path.dirname(path)):
            # CPython retries PermissionError from mkdir/open as a possible name
            # collision on Windows. This event precedes that retry block.
            raise PermissionError(
                "Temporary storage cannot be created in the read-only input snapshot. "
                "Omit dir= or use ZEEK_VALIDATION_SCRATCH. The source was not modified."
            )

    sys.addaudithook(check_target)


if __name__ == "sitecustomize" and os.environ.get("ZEEK_VALIDATION_INPUT_ROOT"):
    install(os.environ["ZEEK_VALIDATION_INPUT_ROOT"])
