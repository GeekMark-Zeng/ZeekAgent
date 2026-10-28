---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# NewTes 坦克大战实机冒烟测试

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

日期：2026-09-22。使用 Computer Use 操作真实 Windows ZeekAgent 客户端；现有 debug 程序加载最新 Vite 界面，连接原有 core-dev 数据。

## 操作与产物

在 NewTes 工作区新建普通会话，要求用 Python 标准库/tkinter 制作小型坦克大战，在独立的 `tank_battle/` 中保存源码、启动说明和必要检查。使用已有默认模型，保留工作区权限。会话名称最终为 `Build a Playable Tank Battle Game in Python with tkinter`。

- Session：`session_6f8aeba33a3d482ca8503f5166330d18`
- Run：`run_151457d7cc1f44638ee0cb0f23c68916`
- Workspace：`workspace_8935eadd0b0b4371bd50d829f3062c28`
- 实际目录：`C:\Users\84579\Documents\NewTes\tank_battle`
- 文件：`game.py`、`README.md`、`self_test.py`

首条消息在00:50:05接受，约00:51:22完成首版源码与README写入。模型之后多次调整自检细节，超出本轮最小测试所需；01:02:25通过普通输入框要求停止扩展、直接汇总。该输入于01:02:35生效，运行进入generation 2。默认自动验证因缺少本机命令执行权限暂停；点击“结束运行并记录未完成的验证”后，于01:08:08以succeeded结束，并保留未执行验证的说明。

## 实机观察

工作区切换、顶部归属、分组列表、新会话输入、发送反馈、流式文本、工具状态、停止按钮、自动标题和等待答复卡片都实际操作/观察。写入记录与磁盘文件一致，没有出现图执行崩溃或失败工具调用。等待输入时展示等待答复；终态时运行提示消失、停止按钮恢复为发送按钮，子调用标签均结束。

会话采用`workspace_full`，允许工作区文件工具，不允许`trusted_local`本机Shell。这是已有权限语义；本次没有提升会话权限，也没有把外部检查伪装成ZeekAgent执行证据。默认流程自动调用tester和code-reviewer；操作范围仍限于普通会话与收尾。

## 发现与修复

1. Context权限提示仍指向旧的“设置/权限”，并声称活动运行保持旧权限上限。改为输入框会话权限入口，说明从下一次工具调用起生效，同时保留Plan、Agent与工具限制。
2. 主模型尝试于01:03:05.283成功，执行阶段于01:03:05.391完成，但主消息的`message.completed`直到01:05:26.814才发出。客户端忠实显示了服务端streaming状态，造成输出光标多显示约2分21秒。根因是原生消息结束信号先于模型完成回调到达时，缺少后续封存触发；修复两信号会合、缓冲排空与封存时序。
3. 同一Run普通追问后验证基线被重建，generation 1的18次成功文件操作消失于generation 2的验证范围，导致`original_paths=[]`。该工作区使用文件清单快照，问题并非“没有Git”；现从身份匹配的已确认检查点恢复同一Run原始基线，同时隔离新代次的报告及命令收据，并正确排除净还原路径。
4. 重启后首次打开已完成会话时，工作区详情尚未读回，界面会短暂宣称“正在准备工作区、回复已排队”。现在未知状态不显示准备提示，已有的真实准备进度及失败提示保持可用；新增复现先失败后修复，刷新真实客户端重新载入时也未再出现这条误提示。

代码回归：服务端两处修复共46个不同定向场景通过，客户端Context提示10项、工作区状态与欢迎页14项通过，类型/格式/中文文案检查通过。release包内代码额外执行4项关键回归通过；debug/release运行时的5个修改模块与源码逐文件SHA-256一致，sourceHash为`c0383ac486e2139f79ffc92c4f72b1aae55f5f95ef4b7dba1e6b0a13b1247673`。前后端继续通过既有公开HTTP/SSE与Rust IPC协作，无接口或权限策略变更。按局部修复范围验证，未重复全量套件。

## 游戏独立检查

在ZeekAgent外部以`python -B`进行只读语法检查及实际自检。中间版本26项通过；模型后续修改文件后，对最终文件重新执行自检，30项通过、0失败。GUI检查实际启动窗口、观察敌人与子弹、验证R重开和Space射击；游戏进程正常退出。英文按键需使用英文输入状态，测试后恢复输入法状态。

最终自检时文件摘要：

| 文件 | SHA-256 |
|---|---|
| `game.py` | `81671633232951bd23b4a78a7234d33a93d831985cf7feaf1d0d3e1bd022116f` |
| `self_test.py` | `1dc279f26bc6a7426f72055fd4e2c834b3d89710708a949062322fec09e96e17` |

本轮验证针对普通开发会话及发现的回归；不代表全部模型、操作系统或其他功能均已完成实机验收。

修复后重启真实客户端并重新打开该会话，连接、历史、标题、NewTes归属和终态正确；客户端保持打开。历史运行的验证报告如实保留当时限制，没有事后改写为“在ZeekAgent中测试通过”。服务端修复独立提交为`06fffa2`，完整修复通过源码及包内定向回归确认，没有重复整轮外部模型生成。
