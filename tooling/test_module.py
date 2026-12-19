"""Run the declared focused regression set for one functional module."""

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    with (root / "module-boundaries.toml").open("rb") as stream:
        suites = tomllib.load(stream)["tests"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", choices=sorted(suites))
    parser.add_argument("--list", action="store_true", help="Print the selected test paths only.")
    args, options = parser.parse_known_args()
    selected = suites[args.module]
    for name in selected:
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root / "tests"):
            parser.error("Module tests must stay within the repository test directory.")
    if args.list:
        print("\n".join(selected))
        return 0
    if options[:1] == ["--"]:
        options = options[1:]
    return subprocess.run(
        [sys.executable, "-m", "pytest", *selected, *options], cwd=root, check=False
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
