# 核对交互原型

[English](design-qa.md)

[原型](README.zh-CN.md) · [示例对话](content.zh.md)

先在本地支付示例里验证下表。图片记录的是演示布局。正式应用的图标、任务入口和权限显示以当前 Studio 为准。

| 参考视图 | 操作 | 应能确认 |
| --- | --- | --- |
| [桌面](media/desktop.jpg) | 展开已完成分组，选中订单工单，再给网关追加要求 | 共 10 张工单。左侧消息只派给指定的网关，右侧当前选择不会误收 |
| [窄窗口](media/narrow-status.jpg) | 将视口缩到 760 像素或更窄，打开并关闭工作区状态 | 状态面板以抽屉打开。关闭后焦点回到原按钮，原对话仍在 |
| [模型菜单](media/model-menu.jpg) | 搜索 `deepseek`，先用 Esc 退出，再打开并按 Enter 选择 | Esc 将焦点交还按钮。新选择不改写旧消息中的模型名 |
| [澄清](media/clarification.jpg) | 发送有两个候选的支付核对要求，再提供确切别名 | 澄清前未派发，澄清后只有一个接收方获得一次原始要求 |

## 如何验证

- [路由测试](tests/coordination.test.mjs)核对工单归属、依赖、等待名额和澄清行为。
- [会话测试](tests/session-ui.test.mjs)核对键盘焦点、菜单、复制、草稿高度和历史定位。两组由 `npm test` 运行。
- 真实审批、工作区隔离和恢复使用[正式验证步骤](../../docs/verification/README.zh-CN.md)。独立演示没有这些服务端副作用。
