---
status: current
reviewed: 2026-12-22
---

# Run CoreService separately

[简体中文](core-service.zh-CN.md) · [Handbook](../README.md)

Studio normally manages a bundled service. Use the standalone entry for HTTP development, service debugging or a dedicated test profile.

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` builds the native programs from the locked Cargo workspace. The standalone service defaults to `.dev/core-service/local`. Pass `--data-dir` to choose a different profile. Relative paths start at the repository root. Startup never upgrades or overwrites a legacy database. See [recovery](recovery.md) before selecting old data.

### Check readiness in a second terminal

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

Use `npm run core:dev -- --port 8766` to select another port. Point Studio's external connection at the matching loopback URL. Stop the standalone process with Ctrl+C. Only one service can own a data directory at a time.

### Runtime tools

Use `npm run core:cli -- provider-runtime --help` to inspect a local adapter and `npm run core:cli -- database --help` for the offline maintenance program. Run `npm run core:cli -- health` or `npm run core:cli -- workspaces` to check the running service. Place `--endpoint 127.0.0.1:8766` before the command to select a different port.

Keep the [HTTP service](../reference/api/api-reference.md) on loopback. Host and Origin checks are part of its local trust model.
