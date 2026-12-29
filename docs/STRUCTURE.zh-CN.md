---
status: current
reviewed: 2026-12-29
---

# 怎样维护双语手册

[English](STRUCTURE.md) · [使用手册](README.zh-CN.md)

先确定读者要做的决定，再选页面。以“极简模式能否管理上下文”为例，用户需要知道在哪里查看和清空，开发者需要知道谁能编辑哪一组，维护者需要知道用什么测试验证边界。

## 内容放在哪里

| 位置 | 回答的问题 | 示例 |
| --- | --- | --- |
| 仓库首页和[手册](README.zh-CN.md) | 这个项目做什么，下一篇读什么？ | 从一条需求选择执行方式 |
| [guides](guides/studio-client.zh-CN.md) | 在哪里操作？如何确认结果？ | [查看、压缩或清空上下文](guides/context.zh-CN.md) |
| [architecture](architecture/system.zh-CN.md) | 数据怎样流动？谁做决定？哪些限制始终有效？ | [上下文分组与窗口](architecture/context.zh-CN.md) |
| [overview](overview/project-structure.zh-CN.md) 和 [implementation](implementation/core-service/tool-contracts.zh-CN.md) | 从哪段代码开始？改动涉及哪些边界？ | 新增工具与授权检查 |
| [reference](reference/api/api-reference.zh-CN.md) | 请求、响应、事件、桥接和依赖的准确名称是什么？ | [操作目录](reference/api/operations.zh-CN.md) |
| [verification](verification/README.zh-CN.md) | 如何复现？某个历史样本证明了什么？ | [用量与时间](verification/metrics.zh-CN.md) |
| [roadmap](roadmap/decisions.zh-CN.md) | 范围怎样决定？切换条件是什么？ | [发布与回退](roadmap/core-service-rust-migration.zh-CN.md) |
| [archive](archive/INDEX.zh-CN.md) | 哪些旧记录仍有追溯价值？ | 当时构建的桌面集成记录 |

## 更新一对页面

1. 英文用 `topic.md`，简体中文用同目录下的 `topic.zh-CN.md`。各保留一个一级标题，并给出另一语言和本语言手册的链接。标题逐级展开，正文按阅读顺序分段，保持段落不硬换行。
2. 在 `docs/` 的页面头部写明状态与复核日期。使用 `current` 或 `planned` 标记现行和计划内容。`historical` 或 `expired` 只用于归档。日期记录实际复核时间，历史样本另写构建和测量条件。
3. 先讲做法和结果，再解释细节。分支条件用决策表，跨组件交互用 Mermaid。示例保留真实参数、适用条件和失败路径。截图放在 [assets](assets/)，使用去除私人信息的示例项目。
4. 对照当前实现和测试检查两种语言。命令、字段名、阈值和结论必须一致。区别默认值、可选能力和已测范围。真实委托、受控回放和手动修复副本分别记录。
5. 新增入口时更新手册和相关文章。删除过时说明时同步修复引用。测试输入跟随测试保存。机器契约、许可证和 Agent 执行指令保留原生格式，临时日志与凭据不进入手册。

页面头部示例

~~~yaml
---
status: current
reviewed: 2026-12-29
---
~~~

## 哪些文件由工具生成

- `docs/INDEX*.md` 和 `docs/archive/INDEX*.md` 来自[索引生成器](../tooling/codegen/documentation-index.mjs)。它按目录列出标题、状态、复核日期和规范化换行后的 SHA-256 前缀。
- `reference/api/operations*.md` 与 `reference/api/api-models*.md` 来自[契约生成器](../tooling/codegen/generate-contracts.mjs)。字段改动从 [OpenAPI 源和翻译](reference/api/openapi/README.zh-CN.md)开始。生成后再更新索引。

## 提交前核对

从根目录执行以下命令。检查索引差异，再从手册点开目标页并切换语言。核对目录、锚点、流程图、表格和窄屏下的代码示例。

~~~powershell
npm run docs:index
npm run check:docs
git diff --check
~~~

仅改文字时无需运行产品测试。调整索引生成器时运行 `npm run test:docs`。修改契约或参考页生成逻辑时运行 `npm run check:contracts`、`npm run test:contracts`，并核对没有意外改动 SDK。
