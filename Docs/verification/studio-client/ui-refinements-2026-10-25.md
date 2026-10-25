---
status: current
reviewed: 2026-10-25
---

# 设置留白、整数字号与欢迎区验收

## 修改范围

- 设置分类采用 `scrollbar-gutter: stable both-edges`，内容两侧内边距相等；搜索框同样双侧预留，使输入框和选中矩形对齐，滚动条与内容的间隔保留。
- 字号滑杆按 1 px 调节，显示、持久化和根节点字号都只使用整数；已有小数设置四舍五入后再限制到 12–24 px，默认仍为 14 px。
- 欢迎区 Logo、标题和说明统一居中，移除其重复的“打开文件夹”按钮和对应分支；连接中提示、断开时连接按钮，以及侧栏／输入区的目录选择继续保留。

## 自动化验证

旧实现先执行回归：整数字号、旧小数设置恢复和两个工作区条件下的欢迎区测试共四项失败、二十项通过。修复后运行五个受影响文件：`appearance-fonts.test.tsx`、`conversation-welcome.test.tsx`、`composer-workspace.test.tsx`、`settings-navigation.test.tsx`、`workspace-entry.test.tsx`，共 41 项通过。

renderer/main 类型检查、本地化检查、生产构建通过。没有更改公开接口、服务协议或字体缩放机制，本轮只调整字号取整和局部欢迎／设置样式，因此不重复全量套件。纯居中和间距样式通过实际窗口验证，不叠加镜像 CSS 的测试。

## Computer Use

在正常开发数据目录启动构建后的 Electron 客户端，本地服务正常连接。重启前只读确认原 57 次任务均为成功状态，原客户端托管服务正常退出，日志退出码为 0。未发送 Agent 任务、重置数据或修改工作区项目文件。

- 欢迎区 Logo、标题、说明共享对话面板的中央轴，欢迎区没有目录按钮；侧栏原生目录入口和输入区的“选择工作区”仍在。
- 设置搜索框与分类背景左右缘一致，分类矩形到侧栏两侧的留白相等，右侧不挤占滚动条槽位。
- 初始字号为 15 px，拖动滑杆后显示 18 px，文本即时放大，没有小数；验收后恢复为 15 px，保留原字体族与跟随系统主题。
- 旧小数保存值 17.65 → 18 px 的恢复和持久化由隔离自动化夹具验证，不改用户实际保存值制造测试数据。

截图位于 `.dev/studio-client/screenshots/ui-refinements/`：`welcome-before.jpg`、`welcome-centered.jpg`、`settings-symmetric.jpg`、`text-size-integer-18.jpg`。日志位于 `.dev/studio-client/reports/ui-polish-integer-welcome-*.log`。最终客户端保持运行。
