---
name: zeek-verification
description: Choose proportionate tests and completion checks for code changes or release preparation.
when_to_use: Choose proportionate tests and completion checks for code changes or release preparation.
metadata:
  revision: "zeek.skills/8"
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
For a user-facing product, include the intended visual and interaction result in those same
requirements. Inspect actual rendered composition, legibility, spacing, responsive layout and
important interaction states when authorized tools support it. A high test count or static DOM
structure does not prove a polished interface. Distinguish concrete usability and composition
defects from subjective restyling; reuse unchanged supported visual evidence during repairs.
Check important feature combinations through a natural end-to-end journey. Preserve the real
transition state instead of resetting it solely to obtain a passing assertion. Include concrete
interaction risks in the existing scenario rather than adding a separate review stage.
For a promised failure contract, inspect acquisition, loading and use through the real entry
point. A dependency file being unchanged does not waive an affected required behavior. Reuse
the relevant existing checks and supplement the concrete uncovered boundary.
If rendering is unavailable, preserve that coverage limit instead of presenting source review
as visual acceptance. Do not add a separate design/review stage or bypass environment controls.
Use deterministic fixtures and observable state boundaries instead of arbitrary sleeps.
Choose the project's canonical test entry before adding tests, and include new tests in that
entry in the same change. Check helper names and imports against actual exports. A setup failure
does not reproduce the product defect. For browser focus and keyboard assertions, distinguish
the required user outcome from an assumed control target; use observed platform semantics unless
the project explicitly defines a different contract. Preserve real failures and their evidence.
When page/controller wiring changes, focused tests should load the actual entry point and
exercise its required transitions. Core-only tests, syntax checks and element-name assertions
do not establish that integration. Reuse or extend relevant fixtures instead of borrowing a
neighboring application's harness or inventing a broad testing framework.

During development, run the minimal affected set once per logical change. Broaden to shared
modules or a full suite when the scope, failure, or project rules justify it. Pure prose or
formatting changes usually need document/static checks rather than new behavioral tests.
After a failure, understand it and rerun the failed scope; do not repeatedly restart the full suite.
For scoped commands, declare the actual source, tests, fixtures and configuration instead of
an entire acceptance directory when unrelated documentation is not read. Captured documentation
changes correctly invalidate a receipt, so choose this dependency closure before the first run.
Include documentation when a check genuinely depends on it; never omit an actual dependency.
Use a test runner's supported invocation, such as explicit Node test filenames; a directory
argument is not interchangeable with file discovery. Inspect saved output rather than rerunning
a passing command to confirm a documented command or recount assertions.

Before reporting completion, inspect the final diff, ensure the original requested scope is
covered, and update affected documentation/contracts. Distinguish passed, failed, skipped,
not run, and environment-blocked checks. Record actual commands and relevant results.
Generated test code is not a passing test. Service/unit tests are not real-account, real-device,
or model-quality acceptance. Report unknown outcomes and remaining work plainly.

