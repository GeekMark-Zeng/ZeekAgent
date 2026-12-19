---
status: current
reviewed: 2026-12-19
---

# 维护手册

[English](STRUCTURE.md) · [使用手册](README.zh-CN.md)

| 位置 | 内容 |
| --- | --- |
| `guides/` | 操作步骤、前置条件与检查方法 |
| `architecture/` | 组件边界和执行规则 |
| `reference/` | 接口维护指南、生成参考页、桥接与依赖 |
| `verification/` | 如何复现检查、解读样本 |
| `roadmap/` | 有稳定编号的决策 |
| `assets/` | 经检查的示例界面截图 |

### 更新页面

1. 英文使用 `topic.md`，简体中文使用同目录的 `topic.zh-CN.md`。范围和示例对应，提供另一语言和本语言手册的直达链接。
2. 每页保留一个一级标题。文件头填写 `status` 与 `reviewed`。使用 `current` 或 `planned` 标记现行页面，日期使用 ISO 格式。`archive/` 只保留仍有用的验证记录。
3. 优先用短示例、图和决策表表达。替换过时说明，测试数据与测试放在一起，临时日志不进入公开文档。
4. 生成页先更新机器契约，再从根目录生成并检查。

~~~powershell
npm run docs:index
npm run check:docs
npm run check:contracts
~~~

机器契约、许可证和 Agent 执行指令保留原生格式。命令示例中的路径、请求键和标识保持一致。
