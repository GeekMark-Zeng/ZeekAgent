---
status: current
reviewed: 2026-12-26
---

# Choose a verification path

[简体中文](README.zh-CN.md) · [Handbook](../README.md)

Start with the smallest meaningful test for a change. For defects, reproduce the failing behavior first. Keep test data separate from the daily profile.

| Change | Root command |
| --- | --- |
| Command routing | `npm run test:entry` |
| Desktop component | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| Server behavior | `npm run core:test -- -p zeekagent-coordination` |
| HTTP contract | `npm run check:contracts` and `npm run test:contracts` |
| Documentation | `npm run test:docs` and `npm run check:docs` |
| Desktop release | `npm run desktop:pack` verifies the image. `npm run test:sidecar` checks the supervisor, native CLI and workspace persistence across restart. |

### Validate the real desktop

Use a temporary profile. Open a workspace, inspect a previous task and diff, switch language and theme, and check keyboard focus in a narrow window. Exercise a declined permission, disconnection, pending work and normal shutdown. Use `npm run test:desktop-live` for the dedicated Windows suite after preparing the desktop runtime. It checks that the window hides within 500 ms, a second launch cannot reopen a closing window, and the local service shuts down and storage flushes.

### Compare workloads

Use the Windows x64 host with the MSVC Rust toolchain, Node, Electron and the locked Python fixtures. Run `npm run fixtures:setup` and `npm run prepare:sidecar` from the repository root. Use `node evals/runners/runtime.mjs` to check the current sources, compiler, Node version and packaged files without running a workload. Keep the same checkout and package throughout the comparison. Reject runs with changed source or manifest hashes.

| Command | Service and driver |
| --- | --- |
| `npm run eval:load` | The native service runs in its own process. The Python driver and local model communicate with it over loopback HTTP. |
| `npm run eval:load -- --legacy` | The previous service runs from the locked fixtures. Its process includes the Python driver, in-process ASGI requests and a simulated model transport. The old desktop launcher is unnecessary. |

Both use the same packaged browser worker, SDK and [workload](../../tests/benchmarks/test_hyperagent_saturation.py). Each run checks two groups of 14 work orders, 24 execution slots, ten model slots and 142 local requests. The workload has 120 seconds and the child process has 200 seconds. Alternate the starting order across at least three pairs. Retain failures and take the median of the individual P95 values.

A cleanup marker alone cannot establish a clean shutdown. The two drivers keep a single browser waiter, require exit code zero and reject an exit after 12 seconds. The legacy child starts with `-X faulthandler`. When a process fails, record its exit code and any available diagnostic trace locally. Keep diagnostic reruns separate from the complete paired series. See the [Windows results](rust-port.md#paired-gate).

Report the service peak separately from `service_and_browser_peak_mib`, sampled every 50 ms across the service and the browser job. Check `max_gap_ms` for sampling delays. The `event_loop` metric follows the Python driver in both runs. Only the previous service shares that loop. Process memory and CPU therefore have different measurement boundaries.

| Comparison | Matching scope |
| --- | --- |
| Total peak | `service_and_browser_peak_mib.with_driver` adds the driver at each sample. Count the shared legacy PID once. Concurrent working sets can include shared pages. |
| Live after the workload | `live_mib.with_driver` samples all three roles after 300 ms while still paired. Check `delay_ms`. The historical `released_mib` includes different parts of shutdown in each runtime. |
| Writes | Report sample counts. Python measures lock acquisition and Rust measures how long committed jobs waited for the writer. |

`npm run eval:room -- sundial-0123a` only prints the fixed prompt. It does not submit a task. Choose a fresh directory for every run and verify model and mode in Studio.

- Keep the model, prompt, permission, acceptance requirements, worker count and timeouts fixed. Use independent workspaces. Keep manual interventions separate.
- For [event replay](../../tests/runtime/test_hyperagent_event_replay.py), set `ZEEK_HYPER_REPLAY` to `smoke` for two boards or `burst` for 40 consecutive boards. The latter restarts after 20, checks database integrity after each stop and records browser cleanup. Only `24h` can qualify long-term resource use. Enable `ZEEK_HYPER_NATIVE_HEAP=1` to compare live allocations and committed heap space. The SQLite counter covers the loaded process and can be unavailable on static builds.
- A provider test sends data and may be billed. Record actual usage, cached input and provider errors separately from offline results. Do not save keys or unrestricted payloads.

### Reproduce the 400-work-order replay

Use a fresh PowerShell session at the repository root. Each board dispatches ten real work orders with a deterministic local model and a paired Electron browser. The journal under the new temporary directory includes the restart, resource samples and final status. Always choose a new test directory because pytest clears its base directory.

After round 20 the native service restarts. Resubmitting the preceding request must return its completed objective without another model call. Expect 41 local requests per round plus 13 injected rate-limit responses across 40 rounds, for 1,653 total. Both stops must pass SQLite integrity and foreign key checks and leave no browser processes. Confirm the service was alive until the explicit stop, and reject missing memory samples. Report heap, SQLite and process trends separately for each PID.

```powershell
$env:ZEEK_NATIVE_ENDURANCE = '1'
$env:ZEEK_TEST_PACKAGED = '1'
$run = Join-Path $env:TEMP ('zeek-replay-' + [guid]::NewGuid())
npm.cmd run fixtures:test -- -q -s --basetemp=$run tests/benchmarks/test_native_endurance.py -k service_restart
```

### Check two Studio windows

Use a fresh PowerShell session with the locked Cargo dependencies available offline. Run `npm run desktop:pack` first. Keep the default build and release directories. The check compares the installed runtime, the package and the sources before and after the test. One window opens 481 messages and an 80,000-line diff while the other handles 20 read-only orders across five workspaces. The test measures 24 trusted clicks. The native harness uses offscreen windows with background throttling disabled. Five model replies wait during the 20 initial visits and four repeat visits. Report the refresh rate and two-frame timing alongside P95. Foreground window checks are separate.

```powershell
$env:ZEEK_HYPER_STUDIO_LOAD = '1'
npm.cmd run fixtures:test -- -q -s tests/benchmarks/native_studio_workload.py
```

[Windows stability](stability.md) · [Meeting-room results](results.md) · [Test fixtures](../../tests/evaluation/tide/fixtures/)
