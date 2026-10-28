---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# main 分支整体构建与运行验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


日期：2026-09-16。起始提交：`0c5bac7`（main）。CoreService 包版本 `0.1.0rc2`，StudioClient `0.1.0`，Windows x64。

本次重新安装锁定依赖，强制构建服务端 wheel 和完整 Sidecar，并清理、重编译客户端自身的 release 产物。第三方 Cargo 依赖缓存继续复用，未删除用户数据或修改 CoreService 源码。最终生产程序已完成实际启动、发送消息和正常退出验证。

## 构建与检查

| 项目 | 结果 |
|---|---|
| 分支／源码 | 在 main 执行；服务端 543 个 Python 模块与构建模块集合一致，无旧模块残留 |
| 前端依赖 | npm ci 从 package-lock.json 重新安装 274 个包 |
| 服务端依赖 | uv sync --locked --all-extras，141 个已安装包通过兼容性检查 |
| 服务端静态检查 | Ruff 通过；mypy 检查 543 个源文件通过 |
| 服务端兼容性 | tests/compatibility 13 项通过，包含 API／OpenAPI 与固定框架契约 |
| 客户端契约 | 5 项 Node 测试通过；151 操作、313 Schema、127 来源文档和 SDK 元数据无漂移 |
| 前端构建 | TypeScript 与 Vite 生产构建通过；650 项静态中文文案检查通过 |
| Rust／桌面 | MSVC release 构建、Sidecar 启动器和 NSIS 安装包构建通过 |
| 真实两端联调 | 8 项通过：对话 SSE、资源安装／记忆／导出、工作副本审核、工作流调试及 4 项 Sidecar 生命周期 |
| 随包运行时 | 源运行时和最终 release 副本分别通过同一组 4 项检查：包资源、原生命令／venv、正常 EOF 退出和强制退出清理；release 副本用时 14.553 秒 |
| 构建副本清理 | 4 项定向测试通过，包含旧元数据／模块清理及源文件／用户数据保护 |

## 发现并修复的问题

### 文档指纹受换行符影响

首次 check:contracts 报 docs/source-documents.md 漂移；API Schema 和业务代码没有丢失。生成器按原始 Markdown 文本计算哈希，Windows checkout 的 LF／CRLF 转换会改变指纹。新增回归先观察失败，再将文档指纹统一为 LF 文本；真正的正文变化仍使检查失败。清单已按当前源码重新生成，OpenAPI 的原始契约摘要规则保持不变。

### Tauri 构建目录残留旧包元数据

首轮生产程序能够运行，但健康接口回报 0.1.0.dev0。检查发现 `target/release/core-runtime/Lib/site-packages` 同时保留 dev0、rc1、rc2 的 dist-info，而准备后的源运行时只有 rc2。Tauri 的资源复制覆盖当前文件，不删除旧构建多余文件；发布脚本只列出 rc2，问题发生在直接运行构建目录 exe 时。

先让运行时测试指向 release 副本，确认版本断言失败，再在 build.rs 调用受限的构建副本清理。只处理 Cargo OUT_DIR 对应 profile 下的 core-runtime，拒绝异常路径、链接和非目录；不触及源运行时、SDK 数据或用户数据库。随后由 Tauri 复制当前资源。debug／release 构建都使用同一逻辑，避免切分支、升级后混用旧包文件。

## 实际桌面流程

使用独立的 STUDIO_PROFILE_DIR 与 WebView 数据目录，连接本机模型协议测试端点：

1. 启动最终 release 程序，等待 Rust 管理的 Sidecar 就绪。
2. 通过真实 Tauri Channel 注册测试 Provider、工作区和会话。
3. 在界面输入消息并点击发送，观察多次流式更新，检查 Markdown 标题和 TypeScript 高亮。
4. 检查项目简报、模型输入估算、5 项 builtin Skill 和 83 项内置 Provider 目录。
5. 正常关闭窗口，核验退出码与健康端点停止；清理测试数据。

最终健康接口返回 `status=ok`、`storage=ready`、`service_version=0.1.0rc2`。一次模型请求观察到 8 次界面流式更新，Markdown 标题和 TypeScript 高亮均正确渲染；Context 读回系统 2040、对话 21、工具 3059，总计 5120 个估算 Token。内置目录返回 5 项 Skill 和 83 项 Provider。根页面 `scrollY=0`，正常关闭窗口退出码为 0，Sidecar 健康端点全部停止。

![最终生产程序运行验证](../../design/studio-client/assets/main-build-verification.png)

上述过程使用独立本机协议测试端点，验证客户端、Rust、服务端和协议链路，不代表真实云账号或外部模型质量验收。临时脚本、测试工作区和独立 profile 已清理；汇总保存在本地 `.sidecar-build/main-native-result.json`。

## 复现命令

在 StudioClient 中执行：

```powershell
npm ci --cache .npm-cache --no-audit --no-fund
npm run prepare:sidecar -- --force
npm run test:contracts
npm run check:contracts
npm run desktop:build

$env:STUDIO_TEST_RUNTIME_DIR = (Resolve-Path 'src-tauri/target/release/core-runtime').Path
npm run test:sidecar
```

重建前关闭使用该构建目录运行时的 Studio 进程。安装包和 SHA-256 见 [交付产物](release-artifacts.md)。日志保存在本地 `.sidecar-build/main-*.log`，不提交依赖或构建缓存。

仅执行与整体构建／启动相关的契约、兼容性和真实联调，没有重复完整的前端业务或数千项服务端测试。
