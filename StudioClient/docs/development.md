# 开发与构建

目录职责见[项目结构](../../docs/project-structure.md)，验证日志、截图和隔离运行数据遵循[开发产物管理](../../docs/development-artifacts.md)。

首次运行、Sidecar 启动、前端 DevTools、Rust 断点及 CoreService 调试见 [运行与调试指南](run-and-debug.md)。**默认模式会自动启动随包提供的 CoreService。**

## 结构

| 目录 | 职责 |
|---|---|
| `src-tauri/src/transport` | 契约路由、HTTP、错误、SSE、文件完整性和取消 |
| `src-tauri/src/commands` | Tauri Channel 命令、原生文件选择、连接持久化 |
| `src-tauri/src/sidecar`、`src-tauri/src/bridge.rs` | 服务就绪／退出、连接模式与请求隔离 |
| `sidecar/`、`scripts/prepare-sidecar.mjs` | 原生启动器、Python 控制入口和可分发运行时准备 |
| `src/bridge` | Channel 订阅与请求生命周期；不直接访问 CoreService HTTP |
| `src/state` | 资源缓存、版本隔离、冻结分页、Run 事件投影、任务登记 |
| `src/features` | 会话、变更、工作流、设置、资源与后台任务 |
| `src/contracts` | 生成的操作、300 个模型及 65 个静态请求校验器 |
| `src/locales`、`src/styles` | 中英界面与已确认的视觉规范 |
| `tests`、`src-tauri/tests` | 前端行为、传输、契约与隔离真实服务联调 |

## 本机构建环境

验收环境为 Windows x64、Node.js 26.5.1、npm 11.17.0、Rust/Cargo 1.97.1、MSVC、WebView2，以及独立安装的 Python 3.12 CoreService。其他系统需要各自的 Tauri 2 构建依赖；本次未输出 macOS／Linux 安装包。

```powershell
cd StudioClient
npm ci
npm run desktop:dev
```

开发启动会准备固定版本的 Python／CoreService 运行时，拉起 Vite `localhost:1420`、Tauri 和 Sidecar。准备过程需要 uv，最终用户不需要。源码和锁文件未变化时复用缓存。仅查看前端可使用 `npm run dev`，浏览器没有原生服务连接能力。

```powershell
npm run desktop:build
```

产物位于 `src-tauri/target/release/zeekagent-studio.exe` 和 `src-tauri/target/release/bundle/nsis/`。安装包同时携带 `zeekagent-core.exe` 和 `core-runtime/`，不升级外部服务或迁移 `~/.zeek`。直接运行 exe 时需要保留同级运行时文件。当前没有配置代码签名凭据。

## 契约更新

```powershell
npm run contracts
npm run check:contracts
npm run check:locales
npm run typecheck
```

生成器读取仓库中的 CoreService OpenAPI，而非网络上未知版本。生成的 Rust 白名单与前端操作集合必须完全一致。响应类型保留在 TypeScript 模型中，完整响应示例不打入 UI 操作目录，减少启动资源体积。

请求校验器在构建前生成静态 ESM。不要把运行时 Ajv 编译、`unsafe-eval` 或前端 `fetch` 加入正式程序。工作流引擎按需加载；验证器和第三方库按模块分包，字体随程序打包。

修改新功能或修复后先跑受影响用例；多模块交付时再运行一次完整客户端测试。完整命令见 [测试说明](testing.md)。机器生成的依赖锁文件保留标准格式；实现和生成代码按模块拆分，每个代码文件不超过 1,500 行。
