---
status: historical
reviewed: 2026-10-25
---

# 设置侧栏、主题与列表间距验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 自动化证据

- 修改前设置侧栏和搜索的六项行为测试失败；补充的两个系统主题用例同样先失败。
- 实际验收又发现窄窗侧栏占用过宽、切换分类沿用旧滚动位置。先补回归并确认两项失败，再修复有效宽度上限与分类切换滚动复位。
- 设置导航、草稿保存、归档会话和原侧栏行为共 32 项定向测试通过；覆盖的四个文件为 `settings-navigation.test.tsx`、`settings-groups.test.tsx`、`archived-sessions.test.tsx`、`sidebar-actions.test.tsx`。
- 共享应用壳和主题状态发生变化，因此本批执行一次完整前端套件：115 个文件通过，4 个真实运行时文件显式跳过；820 项通过、14 项跳过。跳过项不声称通过。本批不重复全量。
- 窄窗和滚动修复后仅重跑上述四个受影响文件。renderer/main 类型检查、847 个标签的本地化检查和最终客户端生产构建通过。构建保留原有大于 500 kB 的 chunk 提示，非构建失败。
- 未修改 CoreService、数据格式、工作区项目文件或权限边界。

## 真实界面

通过 Computer Use 操作实际 Electron 客户端，使用正常默认开发数据目录；未建立临时 profile。正常关闭前只读确认 57 次原运行均为成功状态，托管服务退出码为 0 后启动最新构建，本地服务保持连接。

| 场景 | 实际结果 |
|---|---|
| 进入设置 | 会话操作替换为搜索框与十个纵向分类，顶部横向分类和侧栏折叠按钮消失 |
| 内容搜索 | 输入“快照准备”仅保留执行分类并显示匹配词；进入后文件快照高级区已展开，滚动可见“快照准备超时”字段 |
| 分类切换 | 执行页滚动后切换常规，标题与主题区重新从顶部显示 |
| 主题 | 三张紧凑卡片；切换浅色后整体配色正确，再选跟随系统恢复系统深色，选择在正常重启后保留 |
| 窄窗口 | 约 760 px 和最小 560 px 下侧栏常驻、卡片单列；560 px 下侧栏有效宽度 220 px，恢复最大化后回到原 335 px 偏好 |
| 宽屏 | 2560 px 窗口中标题、主题、表单和代码预览共享居中内容轴，两侧留白均衡 |
| 相似滚动列表 | 会话选中背景与可见滚动条之间留有 6 px 间隔；字体下拉的选中背景也不再贴住滚动条，Esc 退出未改变字体 |

真实操作未保存任何服务设置值；自动化测试使用隔离夹具核对草稿、版本与精确变更保存。最终客户端停留在常规设置页，搜索已清空、主题选择为跟随系统。既有会话可正常打开，未启动新任务或修改其项目文件。

截图位于 `.dev/studio-client/screenshots/settings-navigation/`：`settings-dark-1440.jpg`、`settings-light-1440.jpg`、`settings-wide-dark.jpg`、`settings-narrow-760.jpg`、`settings-narrow-560.jpg`、`settings-advanced-search.jpg`、`settings-font-list-gutter.jpg`、`session-list-gutter.jpg`。逻辑和构建日志位于 `.dev/studio-client/reports/`，均为本地验收产物，不进入发行包。
