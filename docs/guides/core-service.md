---
status: current
reviewed: 2026-12-19
---

# Run CoreService separately

[简体中文](core-service.zh-CN.md) · [Handbook](../README.md)

Studio normally manages a bundled service. Use the standalone entry for HTTP development, service debugging or a dedicated test profile.

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` runs `uv sync --locked` at the repository root. The other commands use its existing Python 3.12 virtual environment. The default standalone data path is `.dev/core-service/local`. Use an absolute `--data-dir` for a persistent profile. Relative arguments are resolved from the repository root.

### Check readiness in a second terminal

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

Use `npm run core:dev -- --port 8766` to select another port. Point Studio's external connection at the matching loopback URL. Stop the standalone process with Ctrl+C. Only one service can own a data directory at a time.

### Runtime tools

Run `npm run core:cli -- provider-runtime --help` before installing optional provider SDKs. Use `npm run core:cli -- database --help` to inspect offline commands. Maintenance for Studio uses the [bundled interpreter](recovery.md).

Keep the [HTTP service](../reference/api/api-reference.md) on loopback. Host and Origin checks are part of its local trust model.
