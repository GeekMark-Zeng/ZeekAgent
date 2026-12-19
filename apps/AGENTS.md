# Studio and desktop instructions

These rules apply to the Studio UI and the desktop host.

- The user authorized migration to Electron and TypeScript on 2026-10-25. Implement in this directory; preserve the approved Precision Console layout, dark/light themes, English/Chinese UI, separate UI/code fonts, streaming Markdown, syntax highlighting and close, delayed tooltips.
- All CoreService networking, HTTP parsing, SSE and file transfer belong to the trusted TypeScript host under desktop/. Use the explicit sandboxed preload bridge; React must not fetch CoreService directly.
- Never fabricate successful operations or seed production state with prototype data. Preserve conflict, approval, unknown-effect, generation and checkpoint boundaries from CoreService.
- Keep implementation code and comments in English. Encode translated localization JSON values with Unicode escapes; rendered Chinese UI and Chinese documentation remain supported.
- Every code file must remain below 1,500 lines; split by cohesive feature.
- Add meaningful scoped tests for new behavior; reproduce regressions before fixing. Do not repeat full suites unnecessarily.
- Update ../docs/archive/history/studio-client/implementation.md for every completed part and commit that part automatically, as the user requested. Record implementation evidence in the timeline and current behavior in the maintained guides. Limit commits to this client's work and the authorized prototype cleanup.
- Preserve the React UI, current contracts, permissions and process ownership. Do not introduce Node access in the renderer, disable its sandbox, or retain a second desktop implementation. Keep only visual reference evidence for regression review; never ship a mock runtime.
- Put temporary logs, reports, screenshots and isolated profiles in the repository-root `.dev/studio-client/` by category and task. Keep maintained documents in repository-root `docs/`, dated evidence and retired assets in `docs/archive/`, current design assets alongside their maintained specification, and tool-managed caches in their configured locations. See `../docs/overview/project-structure.md`, `../docs/guides/development-artifacts.md` and `../docs/STRUCTURE.md`.
