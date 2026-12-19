"""Standalone standard-library acceptance checks; never copied into agent projects.

This runs generated Python with local host privileges. It is not a sandbox or an
adversarial grading boundary. Use a disposable evaluation machine for live runs.
"""

import importlib
import sqlite3
import sys
import unittest
from pathlib import Path
from typing import Any


def rejects(function: Any, *args: Any) -> None:
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError("Expected ValueError for invalid input")


def check(name: str, root: Path) -> None:
    sys.path.insert(0, str(root))
    if name == "greeting":
        return
    if name == "stable-unique":
        function = importlib.import_module("unique").stable_unique
        assert function([3, 1, 3, 2]) == [3, 1, 2]
        assert function(iter(["b", "a", "b"])) == ["b", "a"]
        assert function([]) == []
        assert function([None, "a", 1, None]) == [None, "a", 1]
    elif name == "checkout":
        pricing = importlib.import_module("pricing")
        checkout = importlib.import_module("checkout")
        assert pricing.line_total(17, 3) == 51
        assert checkout.total([(17, 3), (5, 2), (2, 0)]) == 61
        assert checkout.total([]) == 0
        for invalid in (-1, True, "3", 1.5, None):
            rejects(pricing.line_total, invalid, 2)
            rejects(pricing.line_total, 2, invalid)
            rejects(checkout.total, [(2, invalid)])
    elif name == "api-alias":
        function = importlib.import_module("api").normalize_request
        assert function({}) == 20
        for key in ("page_size", "limit"):
            for valid in (1, 7, 100):
                result = function({key: valid})
                assert type(result) is int and result == valid
            for invalid in (0, 101, True, None, "3", 1.5):
                rejects(function, {key: invalid})
        rejects(function, {"page_size": 2, "limit": 2})
        text = (root / "README.md").read_text(encoding="utf-8")
        assert "page_size" in text and "limit" in text
    elif name == "migration":
        function = importlib.import_module("migration").upgrade
        with sqlite3.connect(":memory:") as connection:
            connection.executescript(
                "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT);"
                "INSERT INTO users VALUES (7, 'Ada'), (9, NULL); PRAGMA user_version=1;"
            )
            function(connection)
            assert connection.execute("PRAGMA user_version").fetchone() == (2,)
            assert connection.execute("SELECT * FROM users ORDER BY id").fetchall() == [
                (7, "Ada", "Ada"),
                (9, None, None),
            ]
            connection.execute("UPDATE users SET display_name='Custom' WHERE id=7")
            connection.commit()
            function(connection)
            assert connection.execute("SELECT display_name FROM users ORDER BY id").fetchall() == [
                ("Custom",),
                (None,),
            ]
        with sqlite3.connect(":memory:") as connection:
            connection.executescript(
                "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT);"
                "INSERT INTO users VALUES (1, 'Keep'); PRAGMA user_version=1;"
                "CREATE TRIGGER reject_update BEFORE UPDATE ON users BEGIN "
                "SELECT RAISE(ABORT, 'injected failure'); END;"
            )
            try:
                function(connection)
            except sqlite3.DatabaseError:
                pass
            else:
                raise AssertionError("Migration must propagate backfill failure")
            assert connection.execute("PRAGMA user_version").fetchone() == (1,)
            assert len(connection.execute("PRAGMA table_info(users)").fetchall()) == 2
            assert connection.execute("SELECT * FROM users").fetchall() == [(1, "Keep")]
    elif name == "zero-average":
        function = importlib.import_module("stats").average
        assert function([None, 0, 4]) == 2
        assert function([0, 0]) == 0
        assert function([-2, 2, None]) == 0
        rejects(function, [])
        rejects(function, [None, None])
    else:
        raise ValueError("Unknown evaluation case")
    suite = unittest.defaultTestLoader.discover(str(root), pattern="test_*.py")
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise AssertionError("Project regression tests failed")


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]))
