"""Keep sealed replay inputs usable even without an installed browser or external projects."""

import hashlib
import json

import pytest

from tests.evaluation.tide.test_paired_touch import CONTRACT, SEALED


@pytest.mark.parametrize("code", ["1679c7", "f9402c"])
def test_sealed_manifest_matches_both_review_viewports(code):
    criteria = json.loads(CONTRACT.read_bytes())[code]
    runs = json.loads(SEALED.read_bytes())["runs"]
    (run,) = [sample for sample in runs if sample["sample"] == code]
    assert run["pair"] == "P4" and criteria["source_run_prefix"] == run["run"]
    manifest = {key: digest.removeprefix("sha256:") for key, digest in run["files"].items()}
    data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(data).hexdigest() == run["frozen_manifest_sha256"]
    for viewport in ("desktop", "narrow"):
        assert sum(item["viewport"] == viewport for item in criteria["original"]) == 2
