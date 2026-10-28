---
status: expired
reviewed: 2026-10-24
---

# 固定快照浏览器验证：官方 Playwright MCP

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> 已被 [Playwright SDK／WebView2 实现](../../../implementation/core-service/browser-sdk.md)替代。以下保留原阶段设计和验证证据，不再代表当前运行路径。浏览器专用 MCP 接入已删除，通用 MCP 保留。

## 路线与取舍

采用官方 `@playwright/mcp@0.0.83`，延期直接集成 Python Playwright SDK。Python SDK 依赖与直连实验脚本已经移除；Node Playwright 是官方 MCP 的传递依赖，不是另一条产品接入路径。

工具的可选 `filename` 仅是输出名称，例如 `narrow-360.png`。服务将其定位到本次进程的私有输出目录，拒绝绝对路径、子目录、设备名和路径别名。命名截图由官方 MCP 返回文件链接时，服务只在所属进程退出后从该目录导入图片并保留产物引用；默认内联截图采用同一持久化机制，源快照始终只读。

构建优先使用 Node 分发自带的许可证；缺失时从官方仓库取得匹配版本的许可证并缓存在构建目录。后续同版本可离线复用，版本变化或缓存内容无效时重新取得，避免每次重建依赖一次额外网络请求。许可证继续随客户端分发。

直接 SDK 需要自行维护动作、定位、可访问性快照、截图和参数合同。MCP 提供这些能力，ZeekAgent 只维护不可省略的准入、原生进程归属、固定输入、产物及回执适配；复用已有 `ManagedMcpClient`、`McpSession` 和协议工具目录，没有再实现一套浏览器动作协议。

来源：[官方 Playwright MCP](https://github.com/microsoft/playwright-mcp)。其 README 明确说明 MCP 与 allowed origins 本身不构成安全边界，所以仍保留 ZeekAgent 的操作系统隔离。

独立 Chromium 的 Windows PSEC 兼容性调查保留。按用户要求，不为浏览器引入 Linux 容器；原候选方案已撤回。[Windows 原生 WebView2 可行性验证](../../verification/core-service/webview2-isolation-2026-10-24.md)已通过启动、真实交互、截图、只读与网络边界、渲染器沙箱和取消检查；尚未接入 `run_browser` 或官方 MCP，当前产品默认仍为 WebKit。没有修改 UI 限制或增加宿主回退。

## 执行与恢复

`run_browser` 接受入口、精确输入文件／子目录和一组官方 MCP 调用。单个场景在新的 WebKit 上下文中顺序执行，首个失败即停止。完整交互、断言、截图可在同一工具调用中完成，避免每点一次就调用模型。空调用列表可观察页面并取得常用官方参数模式；整组工具名和参数在任何页面动作之前对实际目录校验，失败指出 `calls[index].arguments` 并返回相关模式。固定版本没有 `browser_reload`；用官方 `browser_navigate` 重开同一 `https://preview.zeek.invalid/<入口>` 检查存档，其他目标在准入时拒绝。截图显式提供 `{type: "png", scale: "css"}`。

只读输入来自现有 `ValidationTools` 快照。MCP 初始化钩子将 `https://preview.zeek.invalid/` 映射到声明的静态文件，拒绝外部请求、WebSocket、下载、路径穿越、Git 元数据及链接。此虚拟地址不监听宿主端口。Windows 原生沙箱继续拒绝网络、宿主回环和工作区原目录；没有宿主执行回退。未提供的依赖不会从工作区补读。

工具权限、当前任务约束、文件归属、子任务准入和代际检查仍由现有层执行。子 Agent 只有父级已准入的 validation 能力才能得到 `run_browser`。不开放任意 Node 代码、文件上传、安装浏览器、网络改写或 WebMCP。

操作保存为现有快照验证回执，注明 `validation_backend=playwright_mcp`，继续校验输入摘要和运行时指纹。已确认成功的同一操作恢复时返回原回执，不重新启动 MCP。结果未知仍阻断重放。工具有单次超时，取消、权限变化或所有者退出会关闭进程树；没有新增任务总时限或 Token 预算。

进程终止后才导入其专属输出目录，拒绝链接和越界引用。可访问性快照、截图保存为有操作归属的产物，临时目录随后清理。图片能力模型可收到原生图片块；纯文本模型可以检查 DOM 和布局测量，但不能据此声称看过截图或证明视觉美感。

同一工具结果可能同时返回截图文件链接和内联图片，按内容 SHA256 去重后再发布。去重不依赖产物 ID 相同，不缩放图片，也不合并不同截图。

仅打开页面或截图不是执行断言。质量门禁仍检查真实成功进程、快照、所有权及所需行为；浏览器观察不能独自充当必需的执行验证。

## 预检、构建与边界

首次模型调用前，对服务自有的小页面执行真实 MCP 点击与断言。结果按运行时指纹短期缓存，工具集合变化重新探测；缓存不授予执行权限。探测失败时移除不可用工具并提供原因。

构建阶段按 package-lock 安装官方 MCP 及其匹配的 WebKit，随客户端打包 Node、包内容和浏览器。任务运行期间不安装依赖。Python wheel 仅包含接入资源；桌面构建负责浏览器运行时。独立 CoreService 部署者需要同样准备这套运行时，否则工具预检明确不可用。

本轮实测 Chromium 在现有 Windows 隔离内启动失败；WebKit 在相同边界内完成真实点击、断言与截图。因此当前引擎为 WebKit，不能声称完成 Chromium/Firefox 跨浏览器验证。移动视口不是实体触屏。初版针对离线静态产物；需要真实后端或外部网络的任务仍应明确环境限制，不绕过权限。

2026-10-24 的进一步诊断将 Chromium Headless Shell 失败定位到自身沙箱的备用窗口站创建：`CreateAlternateDesktop(kAlternateWinstation)` 返回 `12 / SBOX_ERROR_CANNOT_CREATE_WINSTATION`，随后在初始化断言处以 `0x80000003` 退出。相同原生隔离下的最小 `CreateWindowStationW` 调用返回访问拒绝 `5`。这不同于下载缺失、网页错误或模型超时；在当前 Windows/MXC 组合下尚未找到满足现有全部限制的启动办法。没有禁用 Chromium 沙箱、修改 MXC 授权、放行宿主桌面或加入宿主执行回退。详细证据与未解决边界见 [Chromium 隔离诊断](../../verification/core-service/chromium-isolation-2026-10-24.md)。

浏览器工具返回错误时，进程终止原因现在明确记录为 `error`，顶层报告包含失败工具和简短原因；原始 MCP 步骤仍保留在回执中。启动阶段的原生 stderr 保留至多 4 KiB 的尾部，失败报告最多引用其中 1,000 个字符，总错误摘要不超过 2,000 个字符。该边界只限制诊断文本，不限制模型 Token、任务耗时或验证质量。stderr 不进入 MCP 协议解析；失败不会重连、自动切换引擎或重放已执行步骤。通用退出码仅作为诊断事实，不据此推断具体根因。

浏览器产生的长证据还暴露了复验任务说明重复拼接的问题：正式复验不再从运行交付上下文重复加入已有 handoff 和完整旧报告；验收上下文和持久化产物继续保留它们。派发前显式校验生成的任务合同，保留具体字段错误和原进度，避免越界后仅显示通用图失败。最终交付仍读取完整历史，没有增加模型请求或削弱验证要求。

这是服务管理的 MCP 预设，复用真实 MCP 协议和会话，不能等同于通用 MCP 设置页的所有配置均已实测。通用可写容器 MCP 持有的挂载会阻止稳定基线和验证快照；现在返回具体原因，已成功的调用回执仍保留。关闭连接本身不能补证历史文件边界，缺少边界时恢复仍拒绝重放。浏览器预设采用独立只读快照，不持有这种可写挂载。

## 验证记录

已通过原生双向进程 10 项测试、真实 MCP 点击／截图持久化／取消和访问拒绝、恢复回执复用、参数示例及预检缓存回归。全包 Mypy 和客户端 TypeScript 通过。后续完整任务效果记录在日期验收报告中；这些集成测试不替代真实任务交付评价。
