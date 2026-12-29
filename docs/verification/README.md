---
status: current
reviewed: 2026-12-30
---

# Choose a verification path

[简体中文](README.zh-CN.md) · [Handbook](../README.md)

Pick the smallest check that exercises your change. For a defect, reproduce the failing behavior before implementing and verifying the fix. Use isolated profiles and test workspaces.

[Choose checks](#choose-checks-by-change) · [Desktop](#validate-the-real-desktop) · [Recovery](#verify-checkpoint-recovery) · [Workspaces](#reproduce-cross-workspace-checks) · [Recorded results](#read-the-results)

## Choose checks by change

| Surface | Run from the repository root |
| --- | --- |
| Startup and architecture | `npm run test:entry` and `npm run check:architecture` |
| Renderer | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| Context groups, revisions and window fitting | `npm run core:test -- -p zeekagent-context --test views` |
| Standard and Sim tool exposure and continuation | `npm run core:test -- -p zeekagent-runtime --test projection` |
| Core policy | `npm run core:test -- -p zeekagent-coordination` |
| Public contract | `npm run check:contracts` and `npm run test:contracts` |
| Documentation | `npm run test:docs` and `npm run check:docs` |
| Windows runtime | `npm run prepare:sidecar` then `npm run test:sidecar` |
| Packaged desktop | `npm run desktop:pack` checks the built image and native executables |

For **performance regressions**, follow the [service and desktop workloads](workloads.md) to keep concurrency, timeouts and measurement conditions fixed. For a **live model comparison**, read the [coding metrics guide](metrics.md) first. A live submission may incur charges.

## Validate the real desktop

1. Use a [temporary profile](../guides/studio-development.md) and dedicated project. Open a previous session and inspect changes by turn. Switch language and theme and try keyboard navigation in a narrow window.
2. Decline a test approval, disconnect and reconnect. Confirm pending tasks remain discoverable. Check outstanding operations before exiting.
3. Test [continuation and replay](../guides/recovery.md) only in disposable projects. Preview the checkpoint before confirming an action. Check files, original messages, grants and run identities.

Run `npm run test:desktop-live` after preparing the runtime for the Windows integration suite. The checks include hiding the window within 500 ms of closing, rejecting a second launch during shutdown and confirming that the service stops and flushes its store.

## Test the real service without a model account

The [coordination checks](../../tests/compatibility/coordination/) launch the packaged service with an empty profile and a private loopback model. Every request goes through the real HTTP client boundary. Test sessions exercise routing, verified deliveries, report visibility, read grants, interruption and replay. Use a Windows x64 host with Node.js, the Rust MSVC toolchain and the installed desktop dependencies. Run `npm run core:setup` once to cache the locked native dependencies. The measurement commands build their helper offline.

Prepare the sidecar, then choose the relevant checks. For verification changes, begin with coverage planning and independent supplemental tests.

~~~powershell
npm run prepare:sidecar
$cases = @(
    'tests/compatibility/runtime/coverage-planning.test.mjs'
    'tests/compatibility/runtime/goal-supplement.test.mjs'
)
node --experimental-sqlite --test --test-concurrency=1 @cases
~~~

Run `npm run test:compatibility` for a cross-scenario regression pass. For the browser archive check alone, use `npm run eval:load -- --screenshots`.

The screenshot check requires one successful simulated order and five local model requests. It checks the image digest against the archived browser report and rejects mismatched session, run, generation and report identifiers.

### Verify checkpoint recovery

After preparing the sidecar, check recovery and continuation. Each test uses a loopback model, disposable files and a private database.

~~~powershell
$cases = @(
    'tests/compatibility/runtime/checkpoints.test.mjs'
    'tests/compatibility/runtime/terminal-continuation.test.mjs'
)
node --experimental-sqlite --test --test-concurrency=1 @cases
~~~

| Action | Required result |
| --- | --- |
| Pause, restart and continue | Keep the existing run, generation, messages and completed operations. Do not repeat a successful tool. |
| Cancel at a confirmed pause or receive a definitive provider rejection | Allow explicit continuation only from the latest matching agent checkpoint. Apply eligible pending guidance once. An unknown request outcome must still block resubmission. |
| Continue after earlier tasks edited the same project | Compare the original working copy and the continuous sequence of recorded file hashes. Keep each turn’s changes separate. Refuse missing links, intervening edits and superseded permissions. |
| Change files, grant, task owner or verification status | Refuse stale recovery, including after refreshing a diff baseline or editing a file while waiting for a worker. Never reopen a stopped objective or renew exhausted review attempts. |
| Preview and confirm historical replay | Keep the source and create one new run with the original boundary. Reject stale consent, an expired preview, another session or access outside the approved files. |

To **exercise cancellation during desktop use**, run the [interactive browser driver](../../tests/client/helpers/run-mixed-load.mjs).

1. After preparing the sidecar, run `npm run build`. In PowerShell set `$env:STUDIO_MIXED_RECOVERY = '1'` and run `node tests/client/helpers/run-mixed-load.mjs`.
2. In the temporary directory printed by the driver, write `{"action":"start"}` to `command.json`. After two browser cycles the first work order reads a missing file three times. The driver cancels and continues after a confirmed pause.
3. Wait for all five work orders to finish in `run-state.json`, then write `{"action":"finish"}`. Check completed operation IDs, process count and project file digests.

The service can accept continuation before a worker claims it and advances the run version. Run this separately from the 24-slot workload.

### Reproduce cross-workspace checks

These Windows checks use a local model simulator, an isolated data directory and the real runtime. Keep the original permission checks enabled. Start with `npm run prepare:sidecar`. Run the following commands separately so that workspaces and recordings never cross scenarios.

| Command | What to check |
| --- | --- |
| `node tests/compatibility/archives/projects.mjs --reference` | Five projects run concurrently. All seven requirements need current evidence. Archiving a source invalidates dependent findings. |
| `node tests/compatibility/archives/projects.mjs --reference --mode missing-keyboard` | Replacing narrow-screen keystrokes with clicks must prevent completion even when the visible state matches. |
| `node tests/compatibility/archives/council.mjs --reference` | Seven read-only reviews and one joint release decision. An unsupported citation must block the decision. |
| `node tests/compatibility/browser/handoff.mjs --reference` | Inspect the transferred module, the recipient and revocation. A local page check cannot prove contact with a separate service. |
| `node tests/compatibility/browser/replay.mjs --reference` | Check desktop and narrow views, touch input, saved data and fault controls in the browser. |
| `node --test tests/compatibility/runtime/missing-browser-proof.test.mjs` | Passing a logic suite alone cannot satisfy explicit browser interaction requirements. |

`--reference` selects controlled examples. To check a specific archived delivery, use the corresponding driver's `--help` and supply an authorized archive. A missing file or a mismatched digest invalidates the comparison. Keep real provider results [separate](results.md).

## Read the results

| Question | Evidence and scope |
| --- | --- |
| Where did context savings and review gaps show up? | [Astra in Standard, Goal and Sim](harness-runtime.md) compares request size, results and independent checks |
| Are the API, checkpoints and existing data compatible? | [Compatibility matrix](rust-port.md) separates contracts, isolated service tests and historical previews |
| How did saturation, restarts and two windows perform? | [Windows stability](stability.md) includes short runs, 400 work orders and missed interaction targets |
| Why can correct behavior still lead to a block? | [Five meeting-room rounds](results.md) compare project tests, 30 external checks and formal outcomes |
| How do execution paths differ on one task? | [First inventory trial](stock.md) covers Terra Goal, Sol dispatch and Astra Sim |
| How do the two modes compare on one model? | [Paired Astra run](stock-astra.md) compares delivery, usage, performance and gaps |
| What changed in dispatch and evidence binding? | [Goal and Sol follow-up](stock-closure.md) separates live results, isolated copies and replays after fixes |

Each record covers its stated build and environment. A document review date is separate from the observation date.
