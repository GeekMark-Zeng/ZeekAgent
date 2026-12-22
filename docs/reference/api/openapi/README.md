---
status: current
reviewed: 2026-12-22
---

# Maintain OpenAPI

[简体中文](README.zh-CN.md) · [Handbook](../../../README.md)

[Modular YAML](../../../../contracts/api/openapi/openapi.yaml) · [Distributed JSON](../../../../contracts/api/openapi/openapi.json) · [Operation catalog](../operations.md) · [Models](../api-models.md)

1. Update the operation under [paths](../../../../contracts/api/openapi/paths/) and shared shapes under [schemas](../../../../contracts/api/openapi/schemas/). Check the entry point and references in `openapi.yaml`.
2. Update the bundled JSON and compare it with the modular source. Run `npm run fixtures:test -- tests/compatibility/test_openapi_bundle.py tests/compatibility/test_api_inventory.py`.
3. Update [model and field translations](../schema-notes.zh-CN.json). Run `npm run contracts` at the root to generate client bindings, validators, provider support and both reference languages from the bundled JSON.
4. Run `npm run check:contracts`, `npm run test:contracts` and `npm run docs:index`. Inspect generated diffs before committing.

The service exposes its implemented schema at `/openapi.json`. Keep the [workspace bundle schema](../../../../contracts/api/workspace-bundle.schema.json) distinct from the HTTP contract.
