"""Distinguish an explicit rejection from lost or uncertain provider results."""

import os
import time

import pytest

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native HTTP service."
)


@pytest.mark.parametrize(
    "status,delay,count,terminal",
    [
        (429, "1", 2, "failed"),
        (429, "120", 1, "failed"),
        (429, "unparseable", 1, "failed"),
        (408, "1", 1, "recovery_required"),
        (503, "1", 1, "recovery_required"),
    ],
)
def test_only_explicit_rejection_allows_one_bounded_second_attempt(
    tmp_path, status, delay, count, terminal
):
    requests = []

    def reject(body):
        requests.append((time.monotonic(), body))
        return status, b"{}", "application/json", {"Retry-After": delay}

    with local_model(route(reject)) as (endpoint, _):
        with native_client(tmp_path / "service") as client:
            provider(client, endpoint)
            start = begin(client, "Say hello.")
            current = resource(client, run_path(start), FINAL)
            assert current["status"] == terminal, current
            assert len(requests) == count
            if count == 2:
                assert requests[1][0] - requests[0][0] >= 0.99
                assert requests[0][1] == requests[1][1]


def test_cancel_during_backoff_releases_the_original_lease_without_a_second_request(tmp_path):
    requests = []

    def reject(body):
        requests.append(body)
        return 429, b"{}", "application/json", {"Retry-After": "20"}

    with local_model(route(reject)) as (endpoint, _):
        with native_client(tmp_path / "service") as client:
            provider(client, endpoint)
            run = run_path(begin(client, "Say hello."))
            until = time.monotonic() + 5
            while not any(
                op["status"] == "failed" for op in resource(client, run + "/operations")["items"]
            ):
                assert time.monotonic() < until
                time.sleep(0.025)
            current = resource(client, run)
            post(
                client,
                run + "/cancel",
                {
                    "expected_version": current["version"],
                    "expected_generation": current["generation"],
                    "reason": "Cancel during provider wait.",
                },
                status=202,
                headers={"If-Match": f'"{current["version"]}"'},
            )
            done = resource(client, run, FINAL)
            assert done["status"] == "cancelled", done
            assert len(requests) == 1
