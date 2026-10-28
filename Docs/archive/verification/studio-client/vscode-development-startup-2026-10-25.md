---
status: historical
reviewed: 2026-10-25
---

# VS Code 调试白屏与开发入口验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 原因

`launch.json` 设置 `STUDIO_DEV_SERVER=1`，Electron 因此加载 `http://localhost:1420/`。页面请求成功，原日志会记录 `window_ready`，但这不代表 React 已成功挂载。

Vite 的 React 插件默认在内置 HTML 处理后注入内联 Fast Refresh 初始化脚本。宿主开发 CSP 的脚本规则是 `script-src 'self' 'unsafe-eval'`，仍禁止任意内联脚本；初始化被拒绝后，后续组件抛出 `@vitejs/plugin-react can't detect preamble`，根节点保持空白，甚至尚未开始服务连接。

此前调试准备验证只覆盖 Vite 就绪、HTTP 和源码映射，没有在该入口下执行实际 React 渲染；此次补充这一遗漏。生产构建直接使用已打包脚本，因此普通启动成功不能替代开发入口验收。

## 修复

只调整 `vite.config.ts`：将 React 的 HTML 注入钩子设为 `order: pre`，让 Vite 自身把初始化脚本转换成同源 `/index.html?html-proxy&index=0.js` 模块。没有手写脚本代理、放开内联脚本、增加浏览器权限或关闭沙箱；生产 CSP、preload、服务端、开发数据库和项目文件都没有变化。

原 VS Code 启动配置继续使用。停止当前调试后重新 F5 即可；若复用了旧 Vite 后台任务，可先终止 `Studio: Vite`，再重新 F5。

处理顺序采用 [Vite HTML 转换钩子](https://v6.vite.dev/guide/api-plugin#transformindexhtml)提供的前置阶段；安全策略仍由现有 [Electron WebRequest](https://www.electronjs.org/docs/latest/api/web-request#webrequestonheadersreceivedfilter-listener) 处理。

## 回归和边界

新增 `desktop-development-live.test.ts`，已纳入 `test:desktop-live` 默认清单。测试加载 F5 使用的真实已构建宿主和 Vite 页面，采用独立临时 profile，不依赖手工标记成功或实际 Provider；不关闭已经存在的开发服务。

修改前先运行，测试因欢迎页未渲染失败，记录了 CSP 拦截和缺失 preamble 两条控制台错误。修改后同一测试通过，实际得到中文欢迎标题、开发 URL、`sandboxed: true`、`nodeAccess: undefined:undefined`，没有相关控制台错误。测试结束后正常退出临时客户端并清理自有目录。

既有权限／资源边界和启动错误测试共 11 项通过；加上开发入口回归共 12 项。renderer／宿主类型检查、生产构建与新文件格式检查通过。改动集中于开发 HTML 顺序，没有重复执行前端或服务端全量套件。

日志及红绿对比在 `.dev/studio-client/reports/development-startup-*.log`、`.dev/studio-client/reports/development-startup/renderer-before.json` 与 `renderer.json`。本轮通过相同入口和环境标志验证真实 Electron 渲染，没有操作 VS Code 图形界面来声称完成 F5 断点矩阵；主进程断点、renderer 附加及 Vite 源码映射配置沿用既有设置。
