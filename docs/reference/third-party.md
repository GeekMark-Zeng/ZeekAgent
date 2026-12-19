---
status: current
reviewed: 2026-12-19
---

# Dependencies and distribution

[简体中文](third-party.zh-CN.md) · [Handbook](../README.md)

| Component | Authoritative files |
| --- | --- |
| Studio, Electron and packaging | [package.json](../../package.json) · [npm lock](../../package-lock.json) |
| Python service | [pyproject.toml](../../pyproject.toml) · [uv.lock](../../uv.lock) · [runtime constraints](../../requirements.lock.txt) |
| Bundled environment | [Sidecar builder](../../tooling/packaging/prepare-sidecar.mjs) · [vendor files](../../resources/vendor/) |

Upgrade one dependency family at a time. Inspect the lockfile delta, rebuild the relevant artifacts and verify service startup, browser isolation, model adapters and data compatibility. Keep the packaged third-party notices and vendor licenses with the build. Check the exact distributed files before a release.

Install JavaScript and Python dependencies from the root with npm and uv. Each ecosystem has one lockfile. Experiments keep their own dependencies.
