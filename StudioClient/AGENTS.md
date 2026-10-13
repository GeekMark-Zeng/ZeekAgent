# StudioClient Instructions

- The user authorized the production Tauri client on 2026-09-12. Implement in this directory; preserve the approved Precision Console layout, dark/light themes, English/Chinese UI, separate UI/code fonts, streaming Markdown, syntax highlighting and close, delayed tooltips.
- All CoreService networking, HTTP parsing, SSE and file transfer belong to Rust. Exchange response data and stream updates through Tauri IPC Channel; React must not fetch CoreService directly.
- Never fabricate successful operations or seed production state with prototype data. Preserve conflict, approval, unknown-effect, generation and checkpoint boundaries from CoreService.
- Keep implementation code and comments in English. Encode translated localization JSON values with Unicode escapes; rendered Chinese UI and Chinese documentation remain supported.
- Every code file must remain below 1,500 lines; split by cohesive feature.
- Add meaningful scoped tests for new behavior; reproduce regressions before fixing. Do not repeat full suites unnecessarily.
- Update ../Docs/history/studio-client/implementation.md for every completed part and commit that part automatically, as the user requested. Record implementation evidence in the timeline and current behavior in the maintained guides. Limit commits to this client's work and the authorized prototype cleanup.
- Preserve the prototype until the real client and coverage checks are complete, then delete it. Keep only visual reference evidence required for UI regression review, never ship a mock runtime.
- Put temporary logs, reports, screenshots and isolated profiles in the repository-root `.dev/studio-client/` by category and task. Keep formal documents in repository-root `Docs/`, design assets in `Docs/design/studio-client/assets/`, and tool-managed caches in their configured locations. See `../Docs/overview/project-structure.md`, `../Docs/guides/development-artifacts.md` and `../Docs/STRUCTURE.md`.
