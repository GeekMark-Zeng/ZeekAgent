"""Run held-out inventory chains against a reviewed, digest-pinned Python CLI copy."""

import argparse
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from typing import Any

Batch = list[dict[str, Any]]
Inventory = dict[tuple[str, str], int]


class Journal:
    def __init__(self, command: Path, dialect: str, home: Path):
        self.home = home
        self.cli = [sys.executable, "-I", "-B", "-X", "utf8", str(command), "--db", "held.db"]
        self.sku = dialect
        self.batch = ["batch", "-"] if dialect == "item" else ["batch"]
        self.replay = ["replay"] if dialect == "item" else ["replay", "--version"]
        self.identity = "event_id" if dialect == "item" else "id"
        self.source, self.destination = (
            ("from", "to") if dialect == "item" else ("source", "destination")
        )

    def receipt(self, key: str, sku: str, place: str, count: int) -> dict[str, Any]:
        return {
            self.identity: key,
            "type": "receipt",
            self.sku: sku,
            "warehouse": place,
            "quantity": count,
        }

    def move(self, key: str, sku: str, origin: str, target: str, count: int) -> dict[str, Any]:
        return {
            self.identity: key,
            "type": "transfer",
            self.sku: sku,
            self.source: origin,
            self.destination: target,
            "quantity": count,
        }

    def invoke(
        self, args: list[str], events: Batch | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.cli + args,
            cwd=self.home,
            input=json.dumps(events) if events is not None else "",
            capture_output=True,
            encoding="utf8",
            timeout=45,
            check=False,
        )

    def apply(self, batch: Batch, version: int, *, reject: bool = False) -> None:
        result = self.invoke(self.batch, batch)
        if reject:
            assert result.returncode == 2 and result.stderr and "Traceback" not in result.stderr
        else:
            assert result.returncode == 0, result.stderr[:160]
            assert json.loads(result.stdout)["version"] == version

    def check(self, version: int, expected: Inventory, *, historical: bool = False) -> None:
        result = self.invoke([*self.replay, str(version)] if historical else ["balance"])
        assert result.returncode == 0, result.stderr[:160]
        value = json.loads(result.stdout)
        assert value["version"] == version
        rows = value["balances"]
        assert all(type(r["quantity"]) is int and r["quantity"] > 0 for r in rows)
        inventory = {(r[self.sku], r["warehouse"]): r["quantity"] for r in rows}
        assert len(inventory) == len(rows) and inventory == expected, (inventory, expected)


def conflicting_id(j: Journal) -> None:
    initial = j.receipt("r", "A", "west", 9)
    j.apply([initial, j.receipt("s", "a", "west", 1)], 2)
    first = j.move("t", "A", "west", "hub", 6)
    last = j.move("u", "A", "hub", "east", 4)
    j.apply([first, j.receipt("r", "a", "west", 9), last], 2, reject=True)
    j.check(2, {("A", "west"): 9, ("a", "west"): 1})
    j.apply([first, dict(reversed(list(initial.items()))), first, last], 4)
    j.apply([last, first], 4)
    j.check(0, {}, historical=True)
    j.check(3, {("A", "west"): 3, ("A", "hub"): 6, ("a", "west"): 1}, historical=True)
    end = {("A", "west"): 3, ("A", "hub"): 2, ("A", "east"): 4, ("a", "west"): 1}
    j.check(4, end)
    j.check(4, end, historical=True)


def overflowing_destination(j: Journal) -> None:
    limit = 2**63 - 1
    j.apply([j.receipt("one", "x", "A", limit), j.receipt("two", "x", "B", 7)], 2)
    staged = j.move("three", "x", "B", "C", 3)
    blocked = j.move("four", "x", "B", "A", 1)
    j.apply([staged, blocked], 2, reject=True)
    j.check(2, {("x", "A"): limit, ("x", "B"): 7})
    j.apply([j.move("free", "x", "A", "B", 1), staged, blocked], 5)
    j.check(3, {("x", "A"): limit - 1, ("x", "B"): 8}, historical=True)
    j.check(5, {("x", "A"): limit, ("x", "B"): 4, ("x", "C"): 3})


def paired_writers(j: Journal) -> None:
    j.apply([j.receipt("r", "A", "bin", 1), j.receipt("s", "B", "bin", 1)], 2)
    start = Barrier(2)

    def worker(destination: str) -> tuple[str, subprocess.CompletedProcess[str]]:
        batch = [
            j.move("shared", "A", "bin", destination, 1),
            j.move("follow-" + destination, "B", "bin", destination, 1),
        ]
        start.wait(timeout=10)
        return destination, j.invoke(j.batch, batch)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ("red", "blue")))
    assert sorted(p.returncode for _, p in results) == [0, 2]
    assert all("Traceback" not in p.stderr for _, p in results)
    winner = next(name for name, p in results if p.returncode == 0)
    final = {("A", winner): 1, ("B", winner): 1}
    j.check(4, final)
    j.check(4, final, historical=True)
    j.check(2, {("A", "bin"): 1, ("B", "bin"): 1}, historical=True)
    j.apply([j.move("shared", "A", "bin", winner, 1)], 4)


def main() -> None:
    if not __debug__:
        raise RuntimeError("Verification requires assertions.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry", type=Path)
    parser.add_argument("dialect", choices=["item", "sku"])
    parser.add_argument("sha256")
    args = parser.parse_args()
    code = args.entry.read_bytes()
    assert hashlib.sha256(code).hexdigest() == args.sha256, "Delivery digest mismatch"
    for trial in conflicting_id, overflowing_destination, paired_writers:
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "journal.py"
            copy.write_bytes(code)
            trial(Journal(copy, args.dialect, copy.parent))
            print(trial.__name__, "passed")


if __name__ == "__main__":
    main()
