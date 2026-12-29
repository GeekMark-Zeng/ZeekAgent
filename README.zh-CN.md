# ZeekAgent

[English](README.md) · [第一次使用](docs/guides/studio-client.zh-CN.md) · [使用手册](docs/README.zh-CN.md) · [系统架构](docs/architecture/system.zh-CN.md) · [API](docs/reference/api/api-reference.zh-CN.md)

**ZeekAgent 是一款面向本地项目的桌面编程助手。** 你可以让它读懂一段代码、修复缺陷、运行测试，再从同一条答复查看文件改动和执行依据。

一个仓库里的工作可以直接交给工作区 Agent。一次发布同时涉及前端、接口和文档时，可以交给 HyperAgent 按项目派工。主会话汇报进展和阻塞，打开对应工作区就能查看原指令、测试和变更。

[启动应用](#在-windows-x64-上启动) · [模式对照](docs/architecture/execution.zh-CN.md) · [上下文管理](docs/architecture/context.zh-CN.md) · [实测结果](docs/verification/README.zh-CN.md#查阅历次结果)

![工作区中对比缓存方案，右侧查看项目文件](docs/assets/workbench.png)

*工作台示例。表格展示示例项目中两种缓存方案的对比。*

## 在 Windows x64 上启动

在仓库根目录使用 PowerShell。准备 Node.js 22.12+、npm、Rust 的 MSVC x64 工具链、C++ 生成工具和 Windows SDK。首次安装和构建会下载锁定的依赖。

**已有待迁移的资料？** 先在单独的终端设置以下变量，以空白资料试用 Studio。关闭终端后变量失效，测试目录仍保留。完成[离线核对](docs/guides/profile-migration.zh-CN.md)和[切换检查](docs/guides/profile-cutover.zh-CN.md)前，请保留原资料及配套程序。首次使用可跳过此步。

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
~~~

首次检出先安装依赖，再启动桌面端。以后在根目录执行 `npm start` 即可，它等同于 `npm run desktop:dev`。Studio 会启动内置 Rust 服务。

~~~powershell
npm run setup
npm run desktop:dev
~~~

1. 在[服务商与模型](docs/guides/providers-and-models.zh-CN.md)中保存连接，为会话选择支持工具调用的模型。
2. 打开熟悉的项目目录，新建会话并选择「工作区只读」。远程模型可能接收问题、文件片段和工具结果，先核对连接与允许读取的范围。
3. 试试下面的问题。把“导入”换成项目里已有的功能，再展开「执行过程」核对它实际读了哪些文件。

> 找到导入功能的入口，说明重复提交会发生什么。标出文件和行号，不要改动项目。

## 从问题到交付

如果接下来要修复重复导入，先确认允许改动哪些文件，切换到合适的工作区权限，再选择任务的执行方式。

| 执行方式 | 适合怎样的任务 | 怎样收尾 |
| --- | --- | --- |
| [标准](docs/architecture/standard.zh-CN.md) | 日常开发，必要时按范围分工 | 结合改动、风险与明确要求核验 |
| [标准 + Goal](docs/architecture/verification.zh-CN.md) | 希望逐项确认拒绝重复、保护原数据、重启后结果一致 | 独立复核者对照真实执行证据判断 |
| [极简](docs/architecture/minimal.zh-CN.md) | 让一个 Agent 连续调查、修改并测试 | Agent 自主决定补修与交付，保留执行回执 |

每轮任务的改动都能从对应的答复进入[变更页](docs/guides/review.zh-CN.md)，按完整任务或检查点查看。正式验收与交付物行为分开记录，见[同一模型下的两种模式实测](docs/verification/stock-astra.zh-CN.md)。

![左右对照快捷键与存档处理的代码变更](docs/assets/diff.png)

## 一条消息怎样执行

- **模型看见什么**　[提示与工具定义](docs/architecture/model-input.zh-CN.md)、[当前消息组](docs/architecture/context.zh-CN.md)和[长期记忆](docs/architecture/memory.zh-CN.md)共同影响下一次请求。完整对话仍可在 Studio 回看。
- **操作怎样生效**　Electron 宿主连接 [Rust 核心服务](docs/architecture/core-service-rust.zh-CN.md)。模型提出操作，服务复查[权限与输入版本](docs/architecture/tools.zh-CN.md)，保存结果。断线后先核对[恢复位置](docs/guides/recovery.zh-CN.md)。
- **多个项目怎样协作**　[HyperAgent](docs/guides/hyperagent.zh-CN.md) 关联目标和工作区工单。每个工作区保留各自的权限、会话和改动。[工作流和技能](docs/guides/automation.zh-CN.md)可复用固定步骤。

## 在根目录开发

| 命令 | 用途 |
| --- | --- |
| `npm run desktop:dev` | 启动桌面应用，支持界面热更新 |
| `npm run build` | 检查类型并构建客户端 |
| `npm run desktop:run` | 打开已有构建 |
| `npm run core:setup` · `npm run core:dev` | 安装并单独运行本地服务 |
| `npm run check:docs` | 检查双语配对、链接与目录 |

继续阅读[构建与打包](docs/guides/studio-development.zh-CN.md)、[离线测试](docs/verification/README.zh-CN.md)或[仓库地图](docs/overview/project-structure.zh-CN.md)。
