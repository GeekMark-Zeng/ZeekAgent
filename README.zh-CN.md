# ZeekAgent

[English](README.md) · [第一次使用](docs/guides/studio-client.zh-CN.md) · [使用手册](docs/README.zh-CN.md) · [系统架构](docs/architecture/system.zh-CN.md) · [API](docs/reference/api/api-reference.zh-CN.md)

**在一个桌面工作台里，让 AI 协助你读代码、改项目、核对交付。**

只改一个项目时，直接和工作区 Agent 对话。一次发布涉及前端、接口和文档时，把目标交给 HyperAgent。各工作区独立执行，权限和改动各自保留。你可以在主对话里看进展，也可以沿消息链接进入具体工作区，检查代码和测试结果。

**从仓库根目录启动。** 首次使用先运行 `npm run setup`，以后使用 `npm start`。已有旧版数据时，请先按下方步骤隔离试用。

![工作区中对比缓存方案，右侧查看项目文件](docs/assets/workbench.png)

*工作台示例。表格展示示例项目中两种缓存方案的对比。*

## 在 Windows x64 上启动

在仓库根目录构建。请先准备 Node.js 22.12+、npm、MSVC x64 版 Rust、C++ 生成工具和 Windows SDK。初始化会安装锁定版本的客户端依赖，首次构建服务时还会下载锁定版本的 Rust 依赖。

**已有旧版数据时**，请另开 PowerShell，在启动 Studio **之前**设置以下变量，使用独立目录启动随包的 Rust 服务。关闭该终端后变量即失效。完成[离线迁移与恢复核对](docs/guides/studio-development.zh-CN.md)前，请同时保留日常数据和与其匹配的原运行时。

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
~~~

桌面端会启动内置服务。已安装客户端依赖时可跳过初始化。

~~~powershell
npm run setup
npm run desktop:dev
~~~

1. 进入 **设置 → 服务商与模型**，保存连接、测试模型，并为会话选好模型。
2. 打开项目目录，第一次审查可以先选工作区只读。
3. 试着问一句「找到写入缓存的位置，举一个可能读到旧数据的场景，标出文件和行号。」

工作区记录保存在本机。使用远程模型时，提示词和必要的项目上下文可能发送给服务商。处理私有代码前，请核对连接和读取范围。

## 从问题到交付

| 想做什么 | 从哪里开始 |
| --- | --- |
| 在一个仓库里修复问题 | 打开[工作区会话](docs/guides/studio-client.zh-CN.md)，查看工具执行结果，使用内置浏览器 |
| 核对前端和接口是否一致 | 让 [HyperAgent](docs/guides/hyperagent.zh-CN.md) 分工，遇到阻塞时回到来源会话 |
| 看清一次修改影响了哪些文件 | 在[变更和检查点](docs/guides/review.zh-CN.md)之间切换，比较单个步骤或整项任务 |
| 让一个智能体自主完成任务 | [极简模式](docs/architecture/execution.zh-CN.md)由同一个智能体开发、测试、修复并答复 |
| 对交付结果进行独立复核 | 使用 [Goal 验收](docs/architecture/verification.zh-CN.md)，检查每项要求的证据 |
| 复用固定的研发步骤 | 配置[工作流、智能体和技能](docs/guides/automation.zh-CN.md) |

![左右对照快捷键与存档处理的代码变更](docs/assets/diff.png)

## 一条消息怎样执行

Electron 宿主连接本机的 Rust 服务。每项任务都保留执行记录，工具运行前核对权限和隔离输入。可以从检查点继续符合条件的任务，也可以先预览再重放。跨工作区时，HyperAgent 把用户的委托与各工作区会话关联起来。

[查看详细架构](docs/architecture/core-service-rust.zh-CN.md) · [对比任务模式](docs/verification/results.zh-CN.md) · [了解恢复行为](docs/guides/review.zh-CN.md)

## 在根目录开发

| 命令 | 用途 |
| --- | --- |
| `npm run desktop:dev` | 启动桌面应用，支持界面热更新 |
| `npm run build` | 检查类型并构建客户端 |
| `npm run desktop:run` | 打开已有构建 |
| `npm run core:setup` · `npm run core:dev` | 安装并单独运行本地服务 |
| `npm run check:docs` | 检查双语配对、链接与目录 |

继续阅读[构建与打包](docs/guides/studio-development.zh-CN.md)、[离线测试](docs/verification/README.zh-CN.md)或[仓库地图](docs/overview/project-structure.zh-CN.md)。
