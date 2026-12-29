---
status: current
reviewed: 2026-12-29
---

# Dependencies and distribution

[简体中文](third-party.zh-CN.md) · [Handbook](../README.md)

**Check both dependency selection and distribution.** The lockfiles describe build inputs. The package inventory and bundled notices show what users actually receive. Start with the relevant component below.

| Component | Authoritative files |
| --- | --- |
| Studio, Electron and packaging | [package.json](../../package.json) · [npm lock](../../package-lock.json) |
| Native service, CLI, supervisor, monitor, browser worker and migration utility | [Cargo workspace](../../Cargo.toml) · [Cargo.lock](../../Cargo.lock) |
| Native runtime, isolation broker and browser SDK | [Assembly](../../tooling/packaging/prepare-sidecar.mjs) · [Runtime checks](../../tooling/packaging/native-runtime.mjs) · [Vendor files](../../resources/vendor/) |
| Offline export and history verification | [Migration CLI](../../tooling/migration/native/) · [History reader](../../adapters/storage/history-rs/) · [Compatibility suite](../../tests/compatibility/) |

Use the root npm and Cargo lockfiles for [Studio builds](../guides/studio-development.md). The same Rust workspace builds the service and [offline maintenance program](../guides/recovery.md). Provider routes and model profiles are [embedded metadata](../../resources/providers/model-profiles/README.md). No model SDK is installed at request time. Experiments use their own dependencies.

The Windows [Node lock](../../resources/browser_sdk/node-runtime.json) records the version and SHA-256 digests of the executable and license. Workspace tools prefer the registered system Node. If it is absent, the assembled service grants the isolated process access only to the verified `browser_sdk/node.exe`. The SDK directory stays private. Other project tools, including npm, require a trusted installation.

## Update and release checks

1. Upgrade one dependency family at a time. Inspect the lockfile changes and rebuild the affected artifacts. Test startup and shutdown, browser isolation, model adapters, old data and recovery.
2. Inspect the assembled `core-runtime` directory. Check the release executables, the pinned `wxc-exec.exe` isolation broker, `browser_sdk/` and the installation receipt. Keep `RUST-NOTICES.txt`, `MXC-LICENSE.md` and third-party notices shipped with the desktop and browser dependencies.
3. Check the precise files, notices and signing status of the package you intend to distribute. Keep the bound programs unchanged during a profile switch.

## Match checks to the change

| Change | Minimum observations |
| --- | --- |
| Client or desktop runtime | [Startup and reconnect](studio-ipc.md), build, package checks and interaction under an isolated profile |
| Model protocol or capability data | Tool arguments, streaming, explicit unsupported values and editing of existing settings |
| Native dependencies or browser SDK | [Isolation](../architecture/tools.md), command receipts, browser pairing, older profiles and recovery |
| Installer or runtime inventory | [Clean environment and release checks](../guides/studio-development.md#before-distributing-a-build). Record integrity and publisher signing separately |

[Test selection](../verification/README.md) · [Offline capability data](../../resources/providers/model-profiles/README.md)
