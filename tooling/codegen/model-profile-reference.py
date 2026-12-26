"""Extract optional discovery facts from the locked local reference packages."""

import argparse
import ast
import hashlib
import json
import tomllib
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / "resources" / "providers" / "model-profiles"
PACKAGES = ("langchain-openai", "langchain-anthropic")
FIELDS = {
    "max_input_tokens",
    "max_output_tokens",
    "image_inputs",
    "tool_calling",
    "structured_output",
    "reasoning_output",
    "reasoning_effort_levels",
    "reasoning_effort_default",
} | {
    f"{kind}_{side}s"
    for kind in ("text", "image", "audio", "video", "pdf")
    for side in ("input", "output")
}


def facts(source: bytes):
    tree = ast.parse(source.decode("utf-8"))
    assignments = [
        item.value
        for item in tree.body
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id == "_PROFILES"
    ]
    if len(assignments) != 1 or assignments[0] is None:
        raise ValueError("Expected one literal profile catalog.")
    raw = ast.literal_eval(assignments[0])
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Invalid profile catalog.")
    result = {}
    for name, record in raw.items():
        if not isinstance(name, str) or not name or not isinstance(record, dict):
            raise ValueError("Invalid profile or identifier.")
        row = {k: v for k, v in record.items() if k in FIELDS}
        for field, value in row.items():
            if field in {"max_input_tokens", "max_output_tokens"}:
                valid = type(value) is int and 0 <= value <= 2**53 - 1
            elif field == "reasoning_effort_levels":
                valid = isinstance(value, list) and all(isinstance(label, str) for label in value)
            elif field == "reasoning_effort_default":
                valid = isinstance(value, str)
            else:
                valid = isinstance(value, bool)
            if not valid:
                raise ValueError(f"Unexpected type for {name}.{field}.")
        result[name] = row
    return result


def extract():
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    outputs = {}
    for name in PACKAGES:
        (version,) = [pkg["version"] for pkg in lock["package"] if pkg["name"] == name]
        dist = metadata.distribution(name)
        if dist.version != version:
            raise ValueError(f"Expected {name} {version} from uv.lock.")
        path = name.replace("-", "_") + "/data/_profiles.py"
        source = Path(dist.locate_file(path)).read_bytes()
        reference = {
            "package": name,
            "version": version,
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "profiles": facts(source),
        }
        data = json.dumps(reference, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        outputs[f"{name}.json"] = (data + "\n").encode()
        (license_file,) = [
            p for p in dist.files or [] if p.as_posix().endswith(".dist-info/licenses/LICENSE")
        ]
        notice = Path(license_file.locate()).read_bytes()
        if notice != outputs.setdefault("LICENSE", notice):
            raise ValueError("The license notices differ. Review both packages before updating.")
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Verify committed references without writing."
    )
    args = parser.parse_args()
    outputs = extract()
    if not args.check:
        DIRECTORY.mkdir(parents=True, exist_ok=True)
    for name, expected in outputs.items():
        target = DIRECTORY / name
        if args.check:
            if not target.is_file() or target.read_bytes().replace(
                b"\r\n", b"\n"
            ) != expected.replace(b"\r\n", b"\n"):
                raise SystemExit(f"Reference data differs in {name}.")
        else:
            target.write_bytes(expected)
        print(f"{name} checked" if args.check else f"{name} written")


if __name__ == "__main__":
    main()
