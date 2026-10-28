---
status: historical
reviewed: 2026-10-25
---

# 会话搜索与界面字号验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


本文记录 `86ef693` 版本的实际验收。后续用户将字号明确为整数，并调整侧栏留白与欢迎区；当前行为见[后续验收](ui-refinements-2026-10-25.md)。下文的小数字号证据仅对应本阶段版本。

## 自动化

- 新搜索、原列表筛选移除和连续字号测试先执行：旧实现十项失败、二十二项通过，确认缺失行为。
- 复现标题目录晚返回覆盖内容命中的竞态：新增用例先失败，合并有效会话元数据后通过。
- 搜索十项用例覆盖跨页标题、标题与内容去重、旧查询取消／晚响应、分页失败保留与重试、重复游标保护、键盘打开、关闭取消、片段文本转义和跨工作区打开。跨工作区筛选同步同样先用失败回归复现，再修复。
- 字号用例覆盖 `step="any"` 的 17.35 px 设置、重新挂载恢复、默认恢复、范围与无效保存值；原字体族和语言回归保留。
- 修改共享偏好与全局文字样式，本批执行一次完整前端套件：116 个文件通过、4 个运行时文件跳过；831 项通过、14 项跳过。跳过项不计为成功，不重复全量。
- 全量之后的跨工作区修复只复跑搜索与共享偏好呈现两个文件，32 项通过。类型检查、858 个标签的本地化检查及最终生产构建通过；构建仅保留现有大包体积提示。后续窄窗修复为纯样式调整，以生产构建和真实窗口复查验证，不重复逻辑或全量套件。
- 未修改 CoreService、HTTP 契约、数据库格式或工作区项目文件；未关闭 renderer 沙箱或改变桥接权限。

## 真实客户端

通过 Computer Use 操作真实 Electron 客户端，使用原默认数据和正常启动方式。首次截图为黑屏、激活返回 `GetCursorPos failed: Access is denied. (0x80070005)`；用户解锁并聚焦后，重新绑定窗口成功，未修改系统安全设置。

| 实际操作 | 观察结果 |
|---|---|
| 侧栏与设置对齐 | 会话列表只有一处搜索按钮，内联筛选和原搜索入口消失；设置输入框与分类矩形左右缘一致，滚动槽位保留 |
| 初始搜索 | 展示最近会话、工作区和滚动结果，搜索框自动聚焦，未出现底层游标、JSON 或训练表单 |
| 标题和内容合并 | 输入“超级马里奥”，显示原会话及实际消息片段；Enter 打开同一会话，侧栏选中正确，焦点回到搜索入口 |
| 纯内容命中 | Ctrl+K 打开同一个弹窗，输入不在标题里的“蘑菇”，找到含该消息的马里奥会话；不会仅搜索当前加载的正文 |
| 空结果及退出 | 无匹配关键词正常显示简洁空状态，Esc 关闭后原会话保留 |
| 连续调节 | 从默认 14 px 拖到显示约 17.35 px，实际值为连续数值，侧栏、标题、表单和正文即时放大，字体族不变 |
| 保存和恢复 | 调到 24 px 并正常退出／重启，仍显示 24 px；点击恢复默认回到 14 px；最终主题恢复跟随系统 |
| 深浅色和窄窗 | 24 px 下深浅色配色、560 px 窄窗的导航与单列卡片正常；字号与恢复按钮换行后仍可操作，搜索弹窗在最窄窗口也可读可滚动 |

最大字号配合 560 px 窗口时，发现底部本地服务连接行产生横向滚动；调整为自动换行后重新构建启动，相同条件下横向滚动消失，未用裁切或隐藏内容处理。截图保留修复前后状态。

正常关闭日志记录托管服务退出码 0，最终修复版客户端已启动且服务连接正常。只读检查原 57 次运行均为成功；本轮未发送新 Agent 任务、重放检查点或保存服务配置。最终停留在常规设置，搜索清空、默认 14 px、跟随系统。

临时日志位于 `.dev/studio-client/reports/search-typography-*.log`；截图位于 `.dev/studio-client/screenshots/search-typography/`，包括 `search-recent.jpg`、`search-title-and-content.jpg`、`search-content-only.jpg`、`search-empty.jpg`、`settings-aligned-default.jpg`、`settings-continuous-17-35.jpg`、`settings-max-light.jpg`、`settings-max-narrow-before-wrap.jpg`、`settings-max-narrow-fixed.jpg`、`settings-max-narrow-controls.jpg`、`search-max-narrow.jpg` 和 `settings-final-default.jpg`。这些本地验证产物不进入发行包。
