---
status: current
reviewed: 2026-12-29
---

# Maintain OpenAPI

[简体中文](README.zh-CN.md) · [Handbook](../../../README.md)

[Modular YAML](../../../../contracts/api/openapi/openapi.yaml) · [Distributed JSON](../../../../contracts/api/openapi/openapi.json) · [Operation catalog](../operations.md) · [Models](../api-models.md)

## Identify the source of the change

| Change | Start here |
| --- | --- |
| Routes, headers, fields or constraints | Modular contract and behavioral coverage on both sides |
| Chinese field descriptions | [Description map](../schema-notes.zh-CN.json). Preserve identifiers and constraints |
| Navigation, model links or layout | [Reference generator](../../../../tooling/codegen/generate-contracts.mjs). Check for unintended SDK or contract changes |

## Generate and verify

1. Update the operation under [paths](../../../../contracts/api/openapi/paths/) and shared shapes under [schemas](../../../../contracts/api/openapi/schemas/). Check the entry point and references in `openapi.yaml`.
2. Edit [model and field translations](../schema-notes.zh-CN.json). Run `npm run contracts` to bundle the YAML and regenerate the client bindings, validators, provider matrix and bilingual reference.
3. Compare the changes with the frozen inventory. A mismatch fails the check. Document each deliberate extension in the [compatibility check](../../../../tooling/development/service-inventory.mjs) and add a behavioral test. Keep the baseline intact.
4. Run `npm run check:contracts`, `npm run test:contracts` and `npm run docs:index`. Inspect generated diffs before committing.

The service exposes its implemented schema at `/openapi.json`. Keep the [workspace bundle schema](../../../../contracts/api/workspace-bundle.schema.json) distinct from the HTTP contract.

Follow [createTurn](../operations.md#createturn) to the request and response types. Check arrays, integers, nullable values and empty responses. Keep edits in the source because regeneration replaces the reference pages.
