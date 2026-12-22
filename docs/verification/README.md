---
status: current
reviewed: 2026-12-22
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

Run `npm run fixtures:setup` and `npm run prepare:sidecar` first. On Windows use `npm run eval:load` for the native package and `npm run eval:load -- --legacy` for the previous service. Both use the same browser worker and SDK. Each run creates a temporary directory, checks two groups of 14 work orders with 24 execution slots, ten model slots, 142 local requests and the original deadlines, then removes the directory.

`npm run eval:room -- sundial-0123a` only prints the fixed prompt. It does not submit a task. Choose a fresh directory for every run and verify model and mode in Studio.

- Keep the model, prompt, permission, acceptance requirements, worker count and timeouts fixed. Use independent workspaces. Keep manual interventions separate.
- Run offline saturation with `ZEEK_HYPER_SATURATION=1` and [the saturation test](../../tests/benchmarks/test_hyperagent_saturation.py). It needs Windows and the local Electron host.
- For [event replay](../../tests/runtime/test_hyperagent_event_replay.py), set `ZEEK_HYPER_REPLAY` to `smoke` for two boards or `burst` for 40 consecutive boards. The latter restarts after 20, checks database integrity after each stop and records browser cleanup. Only `24h` can qualify long-term resource use. Enable `ZEEK_HYPER_NATIVE_HEAP=1` to compare live allocations and committed heap space. The SQLite counter covers the loaded process and can be unavailable on static builds.
- A provider test sends data and may be billed. Record actual usage, cached input and provider errors separately from offline results. Do not save keys or unrestricted payloads.

### Reproduce the 400-work-order replay

Use a fresh PowerShell session at the repository root. Each board dispatches ten real work orders with a deterministic local model and a paired Electron browser. The journal under the new temporary directory includes the restart, resource samples and final status. Always choose a new test directory because pytest clears its base directory.

```powershell
$env:ZEEK_NATIVE_ENDURANCE = '1'
$env:ZEEK_TEST_PACKAGED = '1'
$run = Join-Path $env:TEMP ('zeek-replay-' + [guid]::NewGuid())
npm.cmd run fixtures:test -- -q -s --basetemp=$run tests/benchmarks/test_native_endurance.py -k service_restart
```

[Windows stability](stability.md) · [Meeting-room results](results.md) · [Test fixtures](../../tests/evaluation/tide/fixtures/)
