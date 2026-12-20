---
status: current
reviewed: 2026-12-20
---

# Choose a verification path

[简体中文](README.zh-CN.md) · [Handbook](../README.md)

Start with the smallest meaningful test for a change. For defects, reproduce the failing behavior first. Keep test data separate from the daily profile.

| Change | Root command |
| --- | --- |
| Command routing | `npm run test:entry` |
| Desktop component | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| Server behavior | `npm run core:test -- -q tests/api/test_hyperagent_milestones.py` |
| HTTP contract | `npm run check:contracts` and `npm run test:contracts` |
| Documentation | `npm run test:docs` and `npm run check:docs` |
| Desktop release | `npm run desktop:pack` checks the Windows package. Follow with `npm run test:sidecar` for isolation, process supervision and SDK relocation. |

### Validate the real desktop

Use a temporary profile. Open a workspace, inspect a previous task and diff, switch language and theme, and check keyboard focus in a narrow window. Exercise a declined permission, disconnection, pending work and normal shutdown. Use `npm run test:desktop-live` for the dedicated Windows suite after preparing the desktop runtime. It checks that the window hides within 500 ms, a second launch cannot reopen a closing window, and the local service shuts down and storage flushes.

### Compare workloads

Run `npm run eval:load` at the root for one offline 24-way Windows test. Each run creates a private temporary working directory outside the checkout and removes it on exit. This avoids inheriting locks or permissions from a shared pytest directory.

`npm run eval:room -- sundial-0123a` only prints the fixed prompt. It does not submit a task. Choose a fresh directory for every run and verify model and mode in Studio.

- Keep the model, prompt, permission, acceptance requirements, worker count and timeouts fixed. Use independent workspaces. Keep manual interventions separate.
- Run offline saturation with `ZEEK_HYPER_SATURATION=1` and [the saturation test](../../tests/benchmarks/test_hyperagent_saturation.py). It needs Windows and the local Electron host.
- For [event replay](../../tests/runtime/test_hyperagent_event_replay.py), use `ZEEK_HYPER_REPLAY=smoke`. Reserve `24h` for an explicit long run. Enable `ZEEK_HYPER_NATIVE_HEAP=1` when sampling the native heap. Compare drained batches and separate retained Python objects, native heap, SQLite and process memory.
- A provider test sends data and may be billed. Record actual usage, cached input and provider errors separately from offline results. Do not save keys or unrestricted payloads.

[Measured outcomes](results.md) · [Test fixtures](../../tests/evaluation/tide/fixtures/)
