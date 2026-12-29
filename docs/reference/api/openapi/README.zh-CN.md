---
status: current
reviewed: 2026-12-29
---

# 维护 OpenAPI

[English](README.md) · [使用手册](../../../README.zh-CN.md)

[模块化 YAML](../../../../contracts/api/openapi/openapi.yaml) · [分发 JSON](../../../../contracts/api/openapi/openapi.json) · [操作目录](../operations.zh-CN.md) · [字段模型](../api-models.zh-CN.md)

## 先确定改动的来源

| 变更 | 从这里开始 |
| --- | --- |
| 路由、请求头、字段与约束 | 模块化契约，补充客户端和服务端行为测试 |
| 中文字段释义 | [双语描述表](../schema-notes.zh-CN.json)，保留标识与约束含义 |
| 操作导航、模型跳转与排版 | [参考页生成器](../../../../tooling/codegen/generate-contracts.mjs)，核对 SDK 和契约没有意外变化 |

## 生成与核对

1. 在 [paths](../../../../contracts/api/openapi/paths/) 修改操作，在 [schemas](../../../../contracts/api/openapi/schemas/) 维护共用结构。核对 `openapi.yaml` 中的入口及引用。
2. 同步[字段译文](../schema-notes.zh-CN.json)，运行 `npm run contracts` 合并模块化 YAML，生成客户端契约、校验器、服务商支持清单与双语参考页。
3. 与封存的接口清单对比。发现差异时检查会失败。确需扩展时，在[兼容性检查](../../../../tooling/development/service-inventory.mjs)中逐项说明差异并补充行为测试，保留原基线。
4. 执行 `npm run check:contracts`、`npm run test:contracts` 和 `npm run docs:index`。提交前查看生成结果的差异。

服务自身通过 `/openapi.json` 提供已实现的接口定义。[工作区导入导出格式](../../../../contracts/api/workspace-bundle.schema.json)与 HTTP 契约分开维护。

检查 [createTurn](../operations.zh-CN.md#createturn) 能否跳到请求和响应类型，确认数组、整数、可空值和无正文响应的展示。生成的参考页会被下次构建覆盖，修改应留在生成源。
