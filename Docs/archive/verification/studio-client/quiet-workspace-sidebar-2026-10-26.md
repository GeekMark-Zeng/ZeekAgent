---
status: historical
reviewed: 2026-10-26
---

# 工作区侧栏精简验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 改动

- 移除侧栏会话树入口及专属样式、翻译。服务 API 和原有会话分叉工具保持原职责，未修改服务端。
- 主新建会话按钮改为透明、图标和文字左对齐，悬停为中性背景、按下为轻量强调色；原键盘焦点保留。显式显示文字，避免非主要按钮自动紧凑显示造成标签隐藏。
- 两个新建入口共用气泡内加号图标：复用已有 Phosphor 气泡，在同一 SVG 内增加中心加号；没有新增图标依赖。
- 列表区标题改为「工作区」（Workspaces），删除搜索按钮旁的快捷键提示及无用翻译；Ctrl/Cmd+K 仍进入原搜索弹窗。
- 左侧栏开关按原可见状态与 `aria-expanded` 同步切换：展开为实心，收起为空心；设置页保持固定展开。

两个新建入口继续使用 `startSessionDraft`。主按钮沿用原最近工作区规则，行内按钮绑定对应工作区；不创建服务端会话、不提交模型任务，不改变已有会话、凭据、质量门禁、权限、隔离或恢复。

## 验证

回归在旧实现上确认失败：开关图标不变化、会话树仍存在、列表标题仍为 Sessions；单独的搜索回归也确认显示 `SearchCtrl K`。修改后通过。

| 检查 | 结果 |
|---|---|
| 定向回归 | 应用壳、侧栏操作、工作区操作／分组／入口、图标按钮和会话搜索共 7 个文件、48 项通过 |
| 完整前端套件 | 本批一次：874 项通过、15 项环境跳过；121 个文件通过 |
| 生产构建 | TypeScript、Vite、Electron main 和沙箱 preload 通过 |
| 本地化 | 842 项静态文案及公开操作检查通过 |
| 服务契约 | 168 项操作、352 个模型、66 个请求校验器一致 |
| 格式与文档 | Prettier、差异空白、文档索引与相对链接检查通过 |

共享图标映射和应用壳发生变化，因此运行一次完整前端套件。没有重复全量。未运行后端套件，因为没有服务端、数据库或网络协议修改；构建仍有原有的大 chunk 提示。

## Computer Use

使用原默认开发数据正常重建启动：

1. 确认侧栏底部会话树消失；新建按钮默认透明，文字可见且靠左，悬停有完整圆角反馈。
2. 点击主新建按钮，仍进入 ZeekTest 草稿；点击工作区行内的气泡加号，也进入对应工作区草稿。没有发送任务或覆盖项目文件。
3. 手动收起和展开左侧栏，实际确认空心／实心图标和可见内容同步切换。
4. 点击不带快捷键提示的搜索按钮，原搜索弹窗正常打开，Esc 正常关闭。
5. 临时切换英文，确认列表标题为 Workspaces，Search 按钮没有快捷键字样；随后恢复原中文。主题和 15 px 字号保持原值。

当前实现见[新建会话](../../../implementation/studio-client/workspace-composer-entry.md#新建会话的工作区)、[搜索入口](../../../implementation/studio-client/conversation-search-and-typography.md#搜索入口与展示)及[窗口布局](../../../implementation/studio-client/electron-host.md#窗口内容布局)。
