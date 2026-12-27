---
status: current
reviewed: 2026-12-27
---

# What counts as verified?

[简体中文](verification.zh-CN.md) · [Handbook](../README.md)

New [Sim tasks](execution.md) finish with the workspace agent’s answer after the service settles outstanding actions. The agent chooses what to test and fix. `not_required` records that no formal gate ran. Use Standard for independent review, Goal or a verified handoff. The formal rules below also apply to older tasks with frozen obligations.

| State | What it establishes |
| --- | --- |
| Execution finished | The run returned. Review the delivery separately. |
| Passed | The required outcome has admissible evidence on the current inputs. |
| Failed | A reproducible observation contradicts the requirement. |
| Blocked | Evidence or an authorized prerequisite is missing. |

### Trace one requirement

1. Keep the original request, assign an owner and identify the concrete outcomes. A multi-part instruction can cite multiple observations. Missing passages remain visible.
2. Bind each claim to its own inspected source or executed assertion. Read-only assignments with explicit checks still need evidence. Behavioral checks require actual execution.
3. For a CLI restart, relaunch the real entry in the named test. For unqualified keyed idempotency, distinguish successful replay, business refusal and transient storage failure. Two citations to the same assertion count once.
4. Reuse a receipt only when its inputs, ownership, scope, environment and capture policy still match. Run missing checks after edits. Keep independent review where mandated.
5. Report what passed, what remains uncertain and where the user can inspect the result.

[CLI evidence](../../core/verification/native/src/cli.rs) connects test code and passing output to the requested entry and the matching read-only snapshot. After a fixed prefix, local lists may grow through `+=`, `append` or `extend` with a literal sequence. A builder can iterate over `**options` with a single extension per iteration. Reflective access to local bindings invalidates this proof. Rebinding or exposing the argument list, changing the entry, returning early or lacking a passing record disqualifies this proof.

The [entry selector](../../core/verification/native/src/requirements.rs) can bind a named Python file or a single package with one `__main__.py`. A second package or an ambiguous file name prevents this inference. A stable alias of `sys.executable` and an in-snapshot ancestor of the test file can identify the same command. A rebound alias or a path above the captured root cannot.

For an unnamed Python CLI with several product modules, the [entry resolver](../../core/verification/native/src/requirements/observed.rs) compares the developer's authorized test files, executable call sites and native child-process observations. It only selects one unambiguous program. Use `sys.executable` with the absolute script path resolved from `__file__` under `python -B -m unittest -v`. A reviewer can confirm or contradict an observation. It cannot nominate a new entry on its own. An explicit module, conflicting packages or missing launches still leave a required restart unverified.

The launch requirement also applies to an existing Python CLI when the task only changes tests. A path such as `store/checkout.py` keeps its directory. A helper, an incidental benchmark or a test runner cannot replace the requested entry. For a business command such as `py -m shop` the current observer cannot prove which file Python loaded. Keep restart evidence blocked until the executable can be identified. Unchanged HTML documentation does not make a CLI test a browser task.

When an earlier input has been removed, first verify the recorded deletion and the old authorization. The remaining inputs must still be readable. Only a later authorized developer launch can supersede the stale observation. The removal still requires review. An unexplained absence, a conflicting receipt or revoked access leaves the check open.

A pre-review reminder can send the writable developer back once for missing checks. The checkpoint binds the entry to that assignment. Resuming rechecks the source, permission and current command receipts. Editing tests or running only one method cannot silently switch the program. An authorized repair can establish the first entry when none was previously available.

For [keyed retries](../../core/verification/native/src/requirements/retries.rs), the reviewer and the acceptance check use the same original requirement IDs. A neighboring conflict clause can supply the key condition within the same assignment. An explicit success-only policy limits this obligation. Otherwise a CLI needs two distinct test methods with at least two observed launches of the entry in each. Running the same method via a different discovery root counts once. The reviewer must still check the saved decision, conflicting content and absence of new effects after state changes. Counts alone cannot prove those results.

On Windows the validation runner starts draining stderr after securing process-tree ownership and before releasing the command. This ties a short-lived launch to its test. Missing references remain gaps. A partial report preserves any outstanding independent review.

### When a test changes

[Replacement coverage](../../core/verification/native/src/regression.rs) ties an existing test to its original and delivered digests. Each changed or removed test needs exactly one passing observation, a current replacement and a validated assertion in the cited execution when required. A removed file can appear in the affected list. It cannot count as an input to a current check.

A new executable unit, sensitive changes, deleted inputs and edits to existing tests require independent review. Adding tests to an ordinary edit leaves these rules unchanged.

The [revision comparison](../../adapters/storage/native/src/verification/revisions.rs) includes a bounded text patch from the approved edit or capture. The reader must still hold file access for the original path. The operation must belong to the developer, workspace copy, run, generation and original permission revision. Unknown, oversized or binary content cannot supply an assertion.

A launcher declaring `*args` can return `prefix + list(args)`. This form requires unmodified positional arguments, an unshadowed built-in, a protected prefix and actual native launch records for that test and entry. The count cannot exceed the reachable calls or the recorded launches. Read-only validation drops an empty `write_paths` list only with explicit nonempty inputs. It never drops a requested write or falls back to a workspace shell.

The [unittest parser](../../core/verification/native/src/command.rs) supplies method identities to suggestions, readiness checks, formal verification and Windows launch records. For example, `test_save (orders.Store)` and `test_save (orders.Store.test_save)` identify the same method. If it appears twice in one receipt, even with one skip, it is ambiguous. Launch calls and assertions must be reachable and the test helper must retain its original binding. A single recorded launch cannot prove a restart.

### How deletions are verified

For a [deleted non-test file](../../core/verification/native/src/removals.rs), the service checks permission, the recorded original bytes, the continuous change history and the absence of the path from the current snapshot. The reviewer links each `removed_paths` entry to the original request and a current replacement. Execution needs a verified assertion. A documentation-only inspection needs a quotation from the current source. The report records deletions in `affected_paths`. Test deletions still require replacement coverage.

For directory removal and Git checkout, paired snapshots establish file changes even when an operation only partially completes. An unknown outcome still requires reconciliation. A tool's success alone cannot establish a file change.

The [report format](../../contracts/schemas/verification-report.schema.json) holds 64 observations and 256 affected paths. More than 64 changed existing test files or 256 deleted files cannot fit. The service keeps all changes, reports the limit and stops automatic review. The same acceptance criteria apply to every file.

### When another review is useful

The [scheduler](../../apps/server/src/review.rs) compares snapshots, capture configuration, check definitions, policy revisions and execution records across recovery. Both ordinary and Goal workflows allow a focused follow-up. If recovery adds no information after a rejected verdict, the gap stays open. A successful content read within scope can trigger another source review. Directory listings, failed reads and progress updates do not count as reading source content. Transient service failures retain their recovery route.

### Closing an ordinary task

```mermaid
flowchart TD
  A[Both ordinary reviews used] --> B{Current gap}
  B -->|Confirmed defect| C[Repair within the remaining limit]
  B -->|Evidence or citation only| D[Collect current evidence read-only]
  C --> D
  D -->|Self-verification allowed and fully supported| E[Pass]
  D -->|New snapshot needing review or assigned source gap| F[At most one read-only closing review]
  F -->|All original checks pass| E
  F -->|Still unresolved| G[Retain gaps and checkpoint]
  B -->|No further repair allowed| G
  D -->|Ineligible for closure| G
```

| During closure | Handling |
| --- | --- |
| Observations omit an original passage, a retained requirement or a changed file | The reviewer can correct references in read-only collection. The full gate still applies. |
| Execution receipts are unavailable | Return the gap to controlled repair within the same limit. |
| Confirmed failures and unverified items coexist | Keep the failed finding. A closing review cannot overturn it. |
| A report already contains 64 items | Carry missing original IDs separately without removing observations. |

[Closing review](../../core/verification/native/src/decision.rs) applies only to automatic acceptance with isolated execution. Two independent model reviews must already have finished for the same development, run and generation. The service checks the policy revision, workspace, immutable inputs and read scope. Replay retains the task identity. A closing review uses model capacity and cannot enable Goal or grant development access. The recorded repair count includes actual repairs and excludes read-only citation fixes.

During formal review, observations can carry `source_passage_ids` directly. The service converts these IDs into a validated citation table. For example, `p3=1,2` links the third original passage to the first and second observations together. Long evidence stays in the original items with only the index in the aggregate. Empty references, invalid citations or missing execution receipts cannot establish a complete pass.

New verification calls return the current file-backed test references with the tool result. An inline diagnostic can provide context. A reference to a nonexistent named test in it blocks the affected observation. The verifier checks other items independently. A directory in the dependency list expands only when the cited current command explicitly captured it and every leaf remains authorized. Omitting an item-level process index can only use the unambiguous processes named by that item's assertions within the declared overall list. An empty or conflicting list never grants this recovery.

### Optional input checks in minimal mode

Minimal mode derives a few test cases from successful Python writes visible in the current invocation. Only complete versions matching their recorded digest qualify. Edits are reconstructed from a known base or skipped. Each source gets at most four kinds of observations with line numbers and inputs where available. Moving a line alone does not repeat the example. Only analysis results are memoized within the execution instance. Recovery reconstructs them from visible receipts.

| Observed operation | What the developer can check |
| --- | --- |
| Digit matching, raw dates or direct JSON field access | Whether equivalent spellings break lookup or missing fields cause partial writes |
| Time precision, rounding or integer conversion through a float | Compare two distinct inputs that can collapse to the same value before storage |
| [Nested JSON](../../core/verification/native/src/advice/shapes.rs) across local calls, loops or unpacking | Change a single object to null, an array or a scalar. Inspect the error, unchanged state and the next valid call |
| Integer bounds, type checks or floating-point comparisons | Integer neighbors derived from each comparator, booleans, non-finite values and valid inputs |
| Date arithmetic, transactions or connection cleanup | Overflow at extremes, commits after exceptions, resource release and the next valid operation |

[Case generation](../../core/verification/native/src/advice/probes.rs) inspects bounded syntax without running project code or regular expressions. It does not know whether a contract allows rounding. A resolved positional call in the same file can carry the origin of a decoded value. Analysis skips unknown targets and reassigned names. JSON examples use synthetic values and omit the original object keys.

[Run feedback](../../core/runtime/src/shortcuts/feedback.rs) supplements a complete, fresh Python validation result in the developer’s request. A successful unittest summary can recall up to two distinct input examples from the written files in scope. Zero cases get a discovery hint. A recognized traceback can point to a matching visible file and line. Reused measurements and truncated error streams produce no new observations. A summary count alone cannot identify a passing test.

### Standard review and older runs

For data integrity or recovery work with a review policy, the [readiness check](../../adapters/storage/native/src/verification/readiness.rs) examines current passing named Python tests. The existing readiness pass can flag a missing check after rejection. Static observations cannot supply an assertion, start a check or satisfy review.

A named test can verify a rejected command by checking its nonzero return code, then running a new command and checking for zero. The [pre-review check](../../core/verification/native/src/readiness.rs) recognizes that sequence in a single executed test body. Inspecting the rejected command's output, rechecking an earlier success or comparing results from different branches cannot supply the later step. This avoids a redundant reminder. Actual acceptance still requires the scoped execution and independent evidence.

### Finding missing CLI evidence

The reviewer sees `verified_cli_launches` by assertion key for a resolved CLI entry. Counts reflect matched launch receipts and the test body, up to two per method. Separate tests with a single launch cannot jointly prove a restart. When automatic binding is enabled, an unambiguous assigned `criterion_id` or `coverage_id` can supply omitted requirement text. Unknown IDs, conflicting IDs and supplied paraphrases cannot substitute for the original. The complete report still has to pass the original schema and evidence checks.

A new Markdown document can invalidate the digest of an entire directory. Before the first review, the [readiness check](../../core/verification/native/src/readiness.rs) may still flag missing CLI retries if removing only newly added, readable Markdown files exactly reconstructs the earlier input. It rechecks the developer, permission, command, environment, outputs and changed test sources. This can only request more evidence. It cannot validate the new tree, provide a launch or sign an assessment.

### Expensive measurements

Keep benchmarks separately runnable. For recognized tests in minimal mode, `test_sets.quick` skips measurement and `test_sets.benchmark` selects it. The same main invocation can reuse a successful standalone Python unittest benchmark during implementation, evidence recovery or repair. This still requires current permission, matching generation, command, timeout, environment, closed inputs and valid observed assertions. Isolated view and verification policy must each match their own recorded digest. Mixed suites, independent reviewers, changed inputs and failed or missing receipts do not qualify.

A new Sim task checks the developer’s own [measurement history](../../adapters/storage/native/src/verification/measurement.rs) without splitting the prompt into criteria. It checks the original instructions for a fresh-run requirement and returns the original process ID for an eligible reference, with `new_process_started=false`. A reference never counts as a second test.

For a separate Python measurement script, standard verification may cite a developer's existing single-line numeric JSON result during ordinary collection. It must match the same command and frozen files, have complete output, a valid elapsed time, a fresh permission check and no newer conflicting run. A referenced measurement cannot count as a new test. Goal, an independently required execution, configured checks and express requests for another sample still run the benchmark. A deliverable described as reproducible does not request a new sample. Explicit repeat counts and requests to rerun or avoid reuse still take precedence.

A declared subdirectory can identify the script. The full tree, including new documents, still participates in the digest. On Windows, a second authorized reference collector may cite a previous successful collector from the same run, generation and input revision. In this isolated environment bytecode writes are disabled. The optional `-B` difference is allowed only between those collectors, with the original `source_argv` disclosed. A script inspecting `orig_argv` requires a new run if the arguments differ. A failed or stale newer observation prevents fallback to an older sample.

When only explicit timeout values differ, the original request digest must match after reconstructing it with the recorded timeout. The process must have finished within both limits. Lookup considers up to 32 recent records for the same inputs and environment. Missing records, unknown duration or excessive elapsed time require execution. The newest failure cannot be skipped. Recovery still compares the original arguments exactly and never rewrites the deadline.

When `reused_measurement=true` and `new_process_started=false`, the process ID identifies the original measurement. Count it only once. To request another sample, pass the latest sample’s `process_id` in `remeasure_process_id`. An older reference or legacy boolean cannot force a repeat of the same valid measurement.

### Starting directories and operation scope

The [initial inventory](../../adapters/storage/native/src/verification/provenance.rs) distinguishes `empty_captured_subtrees` (existing directories with no captured children) from `absent_from_capture` (no entry or descendants captured). Disclosure requires a matching subtree grant and the same capture policy. Resume derives observations from the original snapshot. Missing entries cannot establish physical absence or authorship.

For initially empty directories, `created_and_traced_files` counts files newly written in the run with a verified chain through the reviewed snapshot. The first write binds text to the receipt digest, subsequent changes match prior digests and the final paths and contents must match the captured manifest exactly. A copy, broken chain or directory absent from capture withholds the fact. This supports a clean build requirement. Explicit originality requirements need independent assessment.

[Operation counts](../../adapters/storage/native/src/verification/provenance.rs) allow a single write to create its own ancestor directories. A receipt for the target file remains mandatory. Root-level shells, unknown effects, foreign copies and out-of-scope inputs prevent complete scope counts. Validations started at the root of an isolated read-only snapshot are identified separately. They require the same snapshot ID before and after execution, a matching manifest digest in that workspace, and both declared and expanded inputs within scope. Counts cannot replace executed evidence or independent review.

Review and repair share a delivered dispatch record limited to the workspace name, work item ID and delivery facts. Only authorized subtrees qualify. Direct file reads, listings and searches need matching start and successful completion events from the same session, generation and invocation, with matching paths. Missing, duplicate, out-of-scope or unknown calls suppress read counts. Paired failed artifact lookups with matching IDs are recorded separately. They neither count as workspace file reads nor erase unrelated verified reads. Edit targets and validation inputs retain their separate checks. These facts describe recorded tool activity. They cannot establish every internal process read or code authorship.

### Progress in chat

[Milestones](../../adapters/storage/native/src/hyper/notices.rs) use persisted phase changes. The service checks the active assignment and emits a count for the first qualifying check, investigation or repair per generation. Notifications never supply a passing verdict. Explicit workspace reports and evidence-backed delivery remain separate.

A [workspace result](../../adapters/storage/native/src/hyper/reports.rs) reads the current run generation, its session owner and the recorded checks in one query. If the requested workspace does not own the session, it receives neither a snapshot ID nor any check names or statuses. A missing snapshot or an absent check cannot count as a pass.

[Measured example](../verification/results.md) · [Acceptance code](../../core/verification/native/src/assessment.rs)
