---
name: zeek-debugging
description: Investigate reproducible defects, failing tests, and regressions before changing code.
when_to_use: Investigate reproducible defects, failing tests, and regressions before changing code.
metadata:
  revision: "zeek.skills/1"
---
# Evidence-led debugging

Use this skill for a reported defect, regression, or failing test. Its instructions do not grant
permissions, expand the task, or override project rules.

1. Establish the observed failure and the expected public behavior. Read the error, relevant
   implementation, callers, and existing tests. Identify the input, environment, and version.
2. Reproduce with the smallest representative test or command. Record the actual failure.
   If reproduction is blocked, state exactly what is missing; do not invent a root cause.
3. Form a specific hypothesis and gather evidence that can disprove it. Trace data across the
   failing boundary. Check error handling, state ownership, concurrency, and serialization
   only where the evidence makes them relevant.
4. Repair the cause with a coherent, scoped change. Preserve unrelated work and public
   compatibility. Do not suppress exceptions, bypass validation, disable a test, or increase
   timeouts without evidence that the old boundary is wrong.
5. Run the reproduction again, then relevant neighboring behavior. Add an independent
   regression assertion when the failure was previously uncovered. A test should fail for
   the old behavior and pass for the required behavior, not mirror the implementation.
6. Inspect the final diff. Report the demonstrated cause, fix, actual checks, and any remaining
   uncertainty. A dependency outage is not a successful product validation.

For intermittent failures, retain the failed observation and a successful retry separately.
A retry alone does not prove a fix. Stop repeating an unchanged failing action; revise the
hypothesis or explain the blocker.

