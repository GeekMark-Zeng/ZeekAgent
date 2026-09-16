---
name: zeek-verification
description: Choose proportionate tests and completion checks for code changes or release preparation.
when_to_use: Choose proportionate tests and completion checks for code changes or release preparation.
metadata:
  revision: "zeek.skills/1"
---
# Verification and completion evidence

Read the project's verification rules and discover actual test/build commands from its
configuration or documentation. Inspect a script before executing it; a manifest declaration
is not permission or proof that the command is safe.

Map each material change to an observable requirement. Prefer an existing relevant test and
add coverage for new branches, public interfaces, serialization, or a reproduced bug. Avoid
self-confirming assertions, empty tests, and redundant layers covering the same behavior.
Use deterministic fixtures and observable state boundaries instead of arbitrary sleeps.

During development, run the minimal affected set once per logical change. Broaden to shared
modules or a full suite when the scope, failure, or project rules justify it. Pure prose or
formatting changes usually need document/static checks rather than new behavioral tests.
After a failure, understand it and rerun the failed scope; do not repeatedly restart the full suite.

Before reporting completion, inspect the final diff, ensure the original requested scope is
covered, and update affected documentation/contracts. Distinguish passed, failed, skipped,
not run, and environment-blocked checks. Record actual commands and relevant results.
Generated test code is not a passing test. Service/unit tests are not real-account, real-device,
or model-quality acceptance. Report unknown outcomes and remaining work plainly.

