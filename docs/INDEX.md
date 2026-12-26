---
status: current
reviewed: 2026-12-26
---

# Documentation index

[简体中文](INDEX.zh-CN.md)

[Browse by task](README.md) · [Verification records](archive/INDEX.md)

Run `npm run docs:index` to regenerate. Digests use LF-normalized content.

## Start here

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [ZeekAgent handbook](README.md) | current | 2026-12-22 | 1c12eee09e7e |
| [Maintain the handbook](STRUCTURE.md) | current | 2026-12-19 | 4c41cc283a19 |

## architecture

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [CoreService 2.0 architecture for a Rust implementation](architecture/core-service-rust.md) | current | 2026-12-26 | 945a2b3c2bd3 |
| [Execution and context](architecture/execution.md) | current | 2026-12-22 | 3190e287d30c |
| [How Studio runs a task](architecture/system.md) | current | 2026-12-22 | 6fa79c9e0535 |
| [Tool access and isolation](architecture/tools.md) | current | 2026-12-22 | 5c047d4a0d19 |
| [What counts as verified?](architecture/verification.md) | current | 2026-12-26 | cd77830d309a |

## guides

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Reuse a procedure](guides/automation.md) | current | 2026-12-19 | 333a8e5c56ac |
| [Control what reaches the next turn](guides/context.md) | current | 2026-12-19 | 205015f87dd0 |
| [Run CoreService separately](guides/core-service.md) | current | 2026-12-22 | ec1da9b2e036 |
| [Find data and logs](guides/development-artifacts.md) | current | 2026-12-26 | 733322d72dbd |
| [Coordinate several workspaces](guides/hyperagent.md) | current | 2026-12-26 | 2b054d49254e |
| [Run an isolated MCP server in a Linux image](guides/mcp-container.md) | current | 2026-12-26 | 50b8cb9bb28b |
| [Connect a model](guides/providers-and-models.md) | current | 2026-12-22 | e902fb7a1f1d |
| [Protect and recover data](guides/recovery.md) | current | 2026-12-26 | 14184c05926f |
| [Review a change](guides/review.md) | current | 2026-12-20 | 8020b5516120 |
| [Your first workspace session](guides/studio-client.md) | current | 2026-12-26 | 6df9d0bad7c3 |
| [Build and debug Studio](guides/studio-development.md) | current | 2026-12-26 | 621829ccc707 |
| [Troubleshoot a blocked task](guides/troubleshooting.md) | current | 2026-12-19 | 325fbcd8f81b |

## implementation/core-service

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Register a tool safely](implementation/core-service/tool-contracts.md) | current | 2026-12-22 | 5b8bff98a796 |

## overview

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Repository map](overview/project-structure.md) | current | 2026-12-22 | c43434a4ddaf |

## reference

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Desktop bridge](reference/studio-ipc.md) | current | 2026-12-22 | 418e35becb3f |
| [Dependencies and distribution](reference/third-party.md) | current | 2026-12-22 | c1e5858a5f98 |

## reference/api

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Subscribe to events](reference/api/api-events.md) | current | 2026-12-19 | 25f036c65e39 |
| [Fields · 546 models](reference/api/api-models.md) | current | 2026-12-19 | f4ab34c72cc5 |
| [CoreService HTTP API](reference/api/api-reference.md) | current | 2026-12-22 | 9968bcebcf06 |
| [HTTP · 243 operations · 196 paths](reference/api/operations.md) | current | 2026-12-19 | 7558e0971936 |

## reference/api/openapi

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Maintain OpenAPI](reference/api/openapi/README.md) | current | 2026-12-22 | a69b367ce501 |

## roadmap

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [CoreService 2.0 migration plan for Rust](roadmap/core-service-rust-migration.md) | planned | 2026-12-22 | b8bcf21ac76e |
| [Scope decisions](roadmap/decisions.md) | current | 2026-12-19 | 3148c4d3067d |

## verification

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Choose a verification path](verification/README.md) | current | 2026-12-26 | 292ec337310d |
| [A meeting-room booking system](verification/results.md) | current | 2026-12-20 | e1e8840d9057 |
| [Verification record for the native CoreService](verification/rust-port.md) | current | 2026-12-26 | 29f76ff0952a |
| [Windows stability checks](verification/stability.md) | current | 2026-12-20 | f263acaccf00 |
