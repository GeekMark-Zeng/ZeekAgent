---
status: current
reviewed: 2026-12-19
---

# Dependencies and distribution

[简体中文](third-party.zh-CN.md) · [Handbook](../README.md)

| Component | Authoritative files |
| --- | --- |
| Studio, Electron and packaging | [package.json](../../StudioClient/package.json) · [npm lock](../../StudioClient/package-lock.json) |
| Python service | [pyproject.toml](../../CoreService/pyproject.toml) · [uv.lock](../../CoreService/uv.lock) · [runtime constraints](../../CoreService/requirements.lock.txt) |
| Bundled environment | [Sidecar builder](../../StudioClient/scripts/prepare-sidecar.mjs) · [vendor files](../../CoreService/src/vendor/) |

Upgrade one dependency family at a time. Inspect the lockfile delta, rebuild the relevant artifacts and verify service startup, browser isolation, model adapters and data compatibility. Keep the packaged third-party notices and vendor licenses with the build. Check the exact distributed files before a release.

The root package forwards commands. Client dependencies belong in StudioClient and service dependencies in CoreService. The prototype has a separate lockfile.
