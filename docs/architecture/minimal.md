---
status: current
reviewed: 2026-12-30
---

# The single-agent architecture of Sim

[简体中文](minimal.zh-CN.md) · [Handbook](../README.md) · [Compare modes](execution.md)

Sim (`sim`) gives one workspace agent responsibility for implementation, testing, repair and the answer. It can reply after reading code or edit, test, investigate a failure and decide when to finish. **The host controls authority. The model chooses the work.** For a separate reviewer, start a new task with [Standard + Goal](standard.md).

## One possible repair

~~~mermaid
sequenceDiagram
  participant M as Same agent
  participant H as Rust host
  participant W as Workspace
  M->>H: read the importer
  H->>W: Check path and read
  H-->>M: Contents and revision
  M->>H: edit to add regression test
  H->>W: Verify version and edit
  M->>H: run validation
  H-->>M: Failure and output
  opt Agent chooses to repair
    M->>H: Edit and request retest
    H-->>M: New results
  end
  M->>H: Send answer for settlement
~~~

The service will not insert a restart test the model skipped. A claim of success in the answer does not create a review record. The model can iterate through several repairs without a formal repair loop.

## Why so few tools appear initially

Dynamic discovery is enabled by default. Take a writable workspace with local validation and a tool-capable model. The [initial selection](../../harnesses/minimal/native/src/lib.rs) maps to four development tools plus discovery through the [alias resolver](../../core/tools/src/lib.rs).

| Model call | Typical use | Check |
| --- | --- | --- |
| `read` | `directory` lists a folder, `path` reads a file, `artifact_id` reads an artifact after loading that capability | Select one available source per call |
| `write` | Create or replace a file | Omit `expected_digest` for a new file and supply the current version for replacement |
| `edit` | Apply precise `old_text` and `new_text` substitutions | Match the path and file revision to avoid editing stale content |
| `run` | Defaults to `validation` with declared inputs | Workspace commands require separate loading, authority and `target: workspace`. Supply a program and argument array |
| `search_tools` | Find the browser, content search, context controls, questions or assignment reports | Loading changes later requests and cannot expand authority |

Write tools disappear under read-only access. Loaded workflows and eligible extensions can change the list. Models without tool support receive only supported input. See [requests and tool discovery](model-input.md) for examples.

## What the single-agent rule covers

- **One developer.** Development children, module delegation and recursive dispatch are unavailable. Mentioning other development agents triggers `sim_single_agent`. Extensions cannot reuse reserved names to bypass this restriction.
- **Multiple requests are possible.** Each tool observation can lead to another call. If [scope resolution](../../apps/server/src/tasks/scope.rs) is needed, a separate request under the same actor sees only pending source instructions and existing constraints, without action tools.
- **Authorized inline workflows are allowed.** The workflow and all nested graphs must be free of agent nodes. Approvals, tools and recovery remain bound to the original actor. [Implementation](../../adapters/storage/native/src/workflows/inline.rs) · [Restart during approval](../../tests/compatibility/runtime/inline-approval.test.mjs)
- **An independent assignment can use Sim.** HyperAgent coordinates objectives across workspaces. Each receiving workspace can still complete an independent task in Sim. Cross-workspace files, joint evidence and reassigned checks carry additional conditions.

## Managing context

The [base prompt](../../harnesses/minimal/native/src/lib.rs) asks for the user's language, autonomous implementation, testing and repair within scope, actual results and unresolved issues. The current catalog determines which tools are available. When useful, the agent can discover `manage_context` via `search_tools`, pin a reference, condense adjacent searches or recall originals.

A model may finish without any context calls. The host still applies the same [window selection rules](context.md). Short file references resolve against the path and full digest in the current view. If an observation is no longer visible, the model can read the file again for a new revision.

### Following the same import issue in Sim

1. **Read.** The agent uses `read` to inspect the interface and persistence code. With many irrelevant search results it can load `manage_context` through `search_tools`, then inspect groups, pin the contract or shorten older output in later exchanges.
2. **Distinguish revisions.** Suppose the first version deduplicates in memory and fails after a restart. The failed receipt remains protected. The agent can update persistence and use `run` on the new declared inputs to verify that the same record survives a restart.
3. **Finish.** If the agent only checked the current process, the host does not assign another reviewer to supply the missing restart test. Read the answer for checks actually performed and remaining gaps. Normal completion establishes that execution settled.

Sim usually starts with shorter tool definitions. Later discovery still takes exchanges. Total input depends on the actual calls, tool output and retained context. In a [paired sample](../verification/stock-astra.md), also check whether the agent explored failure paths.

### Local feedback for finding defects

| Feedback | How it helps | Limits |
| --- | --- | --- |
| `revision_ref` | Reference a version in a later edit | Requires a verified visible version |
| `test_sets` | Separate recognized quick tests from expensive benchmarks | Use the offered selection key. Changes to files or methods require a new check |
| `input_probes` | Vary one input and compare state before and after rejection | Depends on structures the source analyzer recognizes |
| `execution_feedback` | Recognize a runner reporting zero cases or clues to a failure | Depends on the executable, arguments and complete preview |
| `check_changed_inputs` | A later edit affects an earlier named test's inputs | Requires a recognized named result |
| `command_inputs_changed` | An earlier successful validation command's declared inputs changed | Also applies to ordinary commands and makes no claim about test success |

These local hints change only the outgoing copy. They trigger no extra model call, process or acceptance evidence. Source probes and test grouping require recognized script and test structures. For example, if a complete `node --test test.mjs` summary reports zero cases, the model can check test discovery. A regular script printing similar text receives no such hint. Exit code zero alone does not establish coverage of the user's requirements. [Projection](../../core/runtime/src/shortcuts/projection.rs) · [Execution feedback](../../core/runtime/src/shortcuts/feedback.rs)

The [source probe](evidence.md#optional-source-probes) can show two raw JSON numbers that round to the same value. The agent decides whether to compare them. This adds no mandatory step or independent reviewer.

## When delivery can finish

[Self-directed delivery](../../adapters/storage/native/src/verification/policy.rs) applies to new `sim` v3 tasks with the ordinary strategy, no workflow run or workflow parent, no separate acceptance duty and no designated handoff files. Older v1 and v2 tasks keep their recorded policies.

After an answer without pending calls, the host checks new input, approvals, background processes, changes and unknown effects. Once settled, it saves the answer with formal status `not_required`. Check which tests the agent actually ran. A claim without a run still needs validation.

[Runtime regressions](../../core/runtime/tests/projection.rs) · [Inspect a run](../guides/review.md) · [Observed speed and omissions](../verification/stock-astra.md)
