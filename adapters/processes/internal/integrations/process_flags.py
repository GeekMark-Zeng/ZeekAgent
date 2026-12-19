"""Keep Windows console flags behind an explicit platform boundary."""

import subprocess
import sys


def creation_flags() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW
    return 0
