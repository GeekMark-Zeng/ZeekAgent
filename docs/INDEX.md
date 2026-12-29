---
status: current
reviewed: 2026-12-29
---

# Documentation index

[简体中文](INDEX.zh-CN.md)

[Browse by task](README.md) · [Verification records](archive/INDEX.md)

Run `npm run docs:index` to regenerate. Digests use LF-normalized content.

## Start here

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [ZeekAgent handbook](README.md) | current | 2026-12-27 | 8f5ab5fc5234 |
| [Maintain the handbook](STRUCTURE.md) | current | 2026-12-27 | e1ddc3a79aab |

## architecture

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [How context enters the next model request](architecture/context.md) | current | 2026-12-29 | 640786b5e1c4 |
| [How HyperAgent dispatches work and receives results](architecture/coordination.md) | current | 2026-12-29 | 29391e5b291d |
| [Inside CoreService](architecture/core-service-rust.md) | current | 2026-12-29 | d1fe5ef75864 |
| [Execution evidence, supplements and benchmark reuse](architecture/evidence.md) | current | 2026-12-29 | 426e5db729eb |
| [How Standard, Goal and Sim run a task](architecture/execution.md) | current | 2026-12-29 | 647b6b6d13e7 |
| [The single-agent architecture of Sim](architecture/minimal.md) | current | 2026-12-29 | 1ca69d50fe1a |
| [Prompts and tools in one model request](architecture/model-input.md) | current | 2026-12-29 | 081466b3aa78 |
| [Standard execution and Goal review](architecture/standard.md) | current | 2026-12-29 | 53c292cf8bab |
| [System architecture and reading paths](architecture/system.md) | current | 2026-12-29 | 8148c8801243 |
| [Tool access and isolation](architecture/tools.md) | current | 2026-12-29 | d241eda0c0b4 |
| [What counts as verified?](architecture/verification.md) | current | 2026-12-29 | 9434e764f1cd |

## guides

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Reuse a procedure](guides/automation.md) | current | 2026-12-19 | 333a8e5c56ac |
| [Control what reaches the next turn](guides/context.md) | current | 2026-12-27 | fa54addd31c4 |
| [Run CoreService separately](guides/core-service.md) | current | 2026-12-27 | 12a15bae4b10 |
| [Find data and logs](guides/development-artifacts.md) | current | 2026-12-26 | 733322d72dbd |
| [Coordinate several workspaces](guides/hyperagent.md) | current | 2026-12-27 | f7110cca78ca |
| [Run an isolated MCP server in a Linux image](guides/mcp-container.md) | current | 2026-12-27 | e6bcf9139517 |
| [Connect a model](guides/providers-and-models.md) | current | 2026-12-27 | bcd4056370de |
| [Protect and recover data](guides/recovery.md) | current | 2026-12-27 | 40e6d5d319b9 |
| [Review a change](guides/review.md) | current | 2026-12-28 | e09efd7fc4aa |
| [Your first workspace session](guides/studio-client.md) | current | 2026-12-28 | ae17228da44d |
| [Build and debug Studio](guides/studio-development.md) | current | 2026-12-27 | 9b4142f419fa |
| [Troubleshoot a blocked task](guides/troubleshooting.md) | current | 2026-12-28 | 9123da9e1538 |

## implementation/core-service

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Register a tool safely](implementation/core-service/tool-contracts.md) | current | 2026-12-27 | fe4a473802e7 |

## overview

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Repository map](overview/project-structure.md) | current | 2026-12-27 | 33256b919850 |

## reference

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Desktop bridge](reference/studio-ipc.md) | current | 2026-12-22 | 418e35becb3f |
| [Dependencies and distribution](reference/third-party.md) | current | 2026-12-27 | 9015a2ceddaa |

## reference/api

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Subscribe to events](reference/api/api-events.md) | current | 2026-12-19 | 25f036c65e39 |
| [Fields · 546 models](reference/api/api-models.md) | current | 2026-12-19 | a265b9d3392d |
| [CoreService HTTP API](reference/api/api-reference.md) | current | 2026-12-22 | 9968bcebcf06 |
| [HTTP · 243 operations · 196 paths](reference/api/operations.md) | current | 2026-12-19 | 7558e0971936 |

## reference/api/openapi

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Maintain OpenAPI](reference/api/openapi/README.md) | current | 2026-12-27 | 3da1ccd02035 |

## roadmap

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Release checks and rollback](roadmap/core-service-rust-migration.md) | current | 2026-12-27 | c13d940e38c7 |
| [Scope decisions](roadmap/decisions.md) | current | 2026-12-27 | 86f221d099c7 |

## verification

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Choose a verification path](verification/README.md) | current | 2026-12-29 | 8261bb883f5f |
| [Live comparison · meeting-room reservations](verification/results.md) | current | 2026-12-28 | 25a2f5a82a62 |
| [CoreService compatibility record](verification/rust-port.md) | current | 2026-12-28 | b936f11834ba |
| [Windows stability checks](verification/stability.md) | current | 2026-12-28 | ee2950b733f4 |
| [Inventory retest with Astra in two modes and Sol as coordinator](verification/stock-astra.md) | current | 2026-12-29 | e5113411012e |
| [Inventory retest with Astra Goal and Sol dispatch](verification/stock-closure.md) | current | 2026-12-29 | bfd12bfb4616 |
| [Multi-warehouse inventory trial](verification/stock.md) | current | 2026-12-29 | a682d3857a8e |
