---
status: current
reviewed: 2026-12-22
---

# 维护 OpenAPI

[English](README.md) · [使用手册](../../../README.zh-CN.md)

[模块化 YAML](../../../../contracts/api/openapi/openapi.yaml) · [分发 JSON](../../../../contracts/api/openapi/openapi.json) · [操作目录](../operations.zh-CN.md) · [字段模型](../api-models.zh-CN.md)

1. 在 [paths](../../../../contracts/api/openapi/paths/) 修改操作，在 [schemas](../../../../contracts/api/openapi/schemas/) 维护共用结构。核对 `openapi.yaml` 中的入口及引用。
2. 同步合并后的 JSON，核对它与模块化源的一致性。运行 `npm run fixtures:test -- tests/compatibility/test_openapi_bundle.py tests/compatibility/test_api_inventory.py`。
3. 在[字段译文](../schema-notes.zh-CN.json)中同步模型和字段说明。然后从根目录执行 `npm run contracts`，读取合并 JSON 并生成客户端契约、校验器、服务商支持清单与双语参考页。
4. 执行 `npm run check:contracts`、`npm run test:contracts` 和 `npm run docs:index`。提交前查看生成结果的差异。

服务自身通过 `/openapi.json` 提供已实现的接口定义。[工作区导入导出格式](../../../../contracts/api/workspace-bundle.schema.json)与 HTTP 契约分开维护。
