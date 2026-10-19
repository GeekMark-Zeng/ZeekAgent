---
name: zeek-verification
description: Choose proportionate tests and completion checks for code changes or release preparation.
when_to_use: Choose proportionate tests and completion checks for code changes or release preparation.
metadata:
  revision: "zeek.skills/3"
---
# Verification and completion evidence

Read the project's verification rules and discover actual test/build commands from its
configuration or documentation. Inspect a script before executing it; a manifest declaration
is not permission or proof that the command is safe.

For an assigned check, start with its changed paths, fixed inputs, implementation handoff and
offered receipts. Discover only missing project rules or commands; do not inventory the whole
workspace or read neighboring test trees just because they exist. Expand to a caller, fixture,
configuration or shared dependency when a concrete acceptance question requires it. Existing
tests for another entry point are not evidence for this change. Reuse supported unchanged
command evidence; a new process ID or a different reporter is not a new coverage requirement.
Complete inline patches already provide source data. For missing bodies, use the supplied
inventory and line counts to batch bounded reads; do not reread supplied complete bodies to
create an observation. An omitted body, incomplete artifact or binary input remains unverified.

Map each material change to an observable requirement. Prefer an existing relevant test and
add coverage for new branches, public interfaces, serialization, or a reproduced bug. Avoid
self-confirming assertions, empty tests, and redundant layers covering the same behavior.
Use deterministic fixtures and observable state boundaries instead of arbitrary sleeps.
When page/controller wiring changes, focused tests should load the actual entry point and
exercise its required transitions. Core-only tests, syntax checks and element-name assertions
do not establish that integration. Reuse or extend relevant fixtures instead of borrowing a
neighboring application's harness or inventing a broad testing framework.

During development, run the minimal affected set once per logical change. Broaden to shared
modules or a full suite when the scope, failure, or project rules justify it. Pure prose or
formatting changes usually need document/static checks rather than new behavioral tests.
After a failure, understand it and rerun the failed scope; do not repeatedly restart the full suite.

Before reporting completion, inspect the final diff, ensure the original requested scope is
covered, and update affected documentation/contracts. Distinguish passed, failed, skipped,
not run, and environment-blocked checks. Record actual commands and relevant results.
Generated test code is not a passing test. Service/unit tests are not real-account, real-device,
or model-quality acceptance. Report unknown outcomes and remaining work plainly.

