# ZeekAgent

[English](README.md) · [第一次使用](docs/guides/studio-client.zh-CN.md) · [使用手册](docs/README.zh-CN.md) · [系统架构](docs/architecture/system.zh-CN.md) · [API](docs/reference/api/api-reference.zh-CN.md)

**在一个桌面工作台里，让 AI 协助你读代码、改项目、核对交付。**

只改一个项目时，直接和工作区 Agent 对话。一次发布涉及前端、接口和文档时，把目标交给 HyperAgent。各工作区独立执行，权限和改动各自保留。你可以在主对话里看进展，也可以沿消息链接进入具体工作区，检查代码和测试结果。

**在仓库根目录运行** `npm start`。首次使用请先运行 `npm run setup`。

![工作区中对比缓存方案，右侧查看项目文件](docs/assets/workbench.png)

*工作台示例。表格展示示例项目中两种缓存方案的对比。*

## 在 Windows x64 上启动

准备 Node.js 22.12 或更高版本、npm 和 uv 0.13.15 或更高版本。在仓库根目录运行以下命令。首次构建需要下载固定版本的 Python 运行时、SDK 和浏览器依赖。

~~~powershell
npm run setup
npm run desktop:dev
~~~

已经安装过客户端依赖，可以跳过第一行。以后直接运行 **`npm start`** 即可。桌面端会自行启动内置服务。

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
| 对交付结果进行独立复核 | 使用 [Goal 验收](docs/architecture/verification.zh-CN.md)，检查每项要求的证据 |
| 复用固定的研发步骤 | 配置[工作流、智能体和技能](docs/guides/automation.zh-CN.md) |

![左右对照快捷键与存档处理的代码变更](docs/assets/diff.png)

## 在根目录开发

| 命令 | 用途 |
| --- | --- |
| `npm run desktop:dev` | 启动桌面应用，支持界面热更新 |
| `npm run build` | 检查类型并构建客户端 |
| `npm run desktop:run` | 打开已有构建 |
| `npm run core:setup` · `npm run core:dev` | 安装并单独运行本地服务 |
| `npm run check:docs` | 检查双语配对、链接与目录 |

继续阅读[构建与打包](docs/guides/studio-development.zh-CN.md)、[离线测试](docs/verification/README.zh-CN.md)或[仓库地图](docs/overview/project-structure.zh-CN.md)。
