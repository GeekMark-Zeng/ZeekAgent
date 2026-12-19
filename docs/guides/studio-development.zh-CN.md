---
status: current
reviewed: 2026-12-19
---

# 构建与调试 Studio

[English](studio-development.md) · [使用手册](../README.zh-CN.md)

在 Windows x64 的仓库根目录运行。准备 Node.js 22.12+、npm 和 uv 0.13.15+。构建使用 CPython 3.12.16。若 uv 不在 PATH 中，可将 `STUDIO_UV` 设为可执行文件的绝对路径。也可使用仓库根目录下的 `.tools/bootstrap/Scripts/uv.exe`。

~~~powershell
npm run setup
npm run desktop:dev
~~~

安装命令按客户端锁文件重新安装依赖并准备 Electron，会替换已安装的客户端依赖。首次检出或依赖更新后运行一次。首次构建需要联网下载运行时和 SDK。

~~~mermaid
flowchart LR
  A[根目录命令] --> B[tooling/development]
  B --> C[装配内置服务]
  C --> D[构建宿主和预加载脚本]
  D --> E[Vite 端口 1420]
  E --> F[Electron]
~~~

### 日常命令

| 目的 | 命令 |
| --- | --- |
| 开发启动 | `npm start` 或 `npm run dev` |
| 检查两端 TypeScript | `npm run typecheck` |
| 更新内置运行时 | `npm run prepare:sidecar` |
| 构建并打开生产界面 | `npm run build` 后运行 `npm run desktop:run` |
| 生成 Windows 解包版 | `npm run desktop:pack` |
| 构建 x64 NSIS 安装包 | `npm run desktop:build` |

开发模式下 React 和 CSS 支持热更新。修改宿主、预加载脚本或服务后需重启。替换运行时前先关闭正在使用它的 Studio。需要空白测试环境时，在新终端中将 `STUDIO_PROFILE_DIR` 设为临时目录的绝对路径。测试后关闭该终端。

**调试。** 用 VS Code 打开仓库，安装推荐的 Python 调试扩展，选择 **ZeekAgent: Full stack**。渲染进程连接 Vite，主进程负责 IPC，Python 断点映射到内置服务。未另设配置时使用开发库。

**数据库变更。** 修改格式或框架兼容性时，同步处理现有开发库，按[离线迁移清单](recovery.zh-CN.md)执行。应用启动时不执行迁移。

**已有模型 SDK。** 移动仓库后，Studio 可以把桌面端管理的虚拟环境重新绑定到相同版本或同一次版本下更新的 Python 补丁版本。程序持有服务及 SDK 独占锁，检查安装身份和平台，只替换 `pyvenv.cfg`，随后隔离启动解释器进行校验。校验失败会恢复原文件。降级或更换次版本需显式安装锁定的环境。修复 SDK 时请保留开发库。

**分发。** 在 `.dev/studio-client/releases/electron` 查看产物。分发完整解包目录或安装包。发布前需检查包内容、第三方声明和签名状态。本机构建成功不能证明已经签名。
