# HyperAgent 交互原型

[English](README.md)

[回到 ZeekAgent](../../README.zh-CN.md) · [正式应用指南](../../docs/guides/hyperagent.zh-CN.md)

用这个独立的 Vite 原型体验跨项目协作。它使用虚构的支付项目、本地路由规则和模拟回执。所有操作都留在演示中，不会连接 CoreService、改变真实项目权限或向服务商发送消息。

![左侧协调对话与右侧工作区状态](media/desktop.jpg)

## 从支付链路示例开始

1. 打开「支付链路联合验收」。示例有 10 张工单，已完成分组默认折叠。展开任意一条，查看接收的指令和执行配置。
2. 保持工单展开，在主对话里发「让网关核对回调」。确认只有 `api-gateway` 收到这条补充。点击右侧工单不会改变输入框的接收者。
3. 试试[接收方不明确和切换模型](content.zh.md)。在窄窗口里通过状态按钮查看工单，关闭后应回到对话。

## 原型可以说明什么

| 能在示例中观察 | 需要在 Studio 核实 |
| --- | --- |
| 当前协调目标、工单关联与模型切换 | 真实模型路由、授权、凭据与调用用量 |
| 「推进一步」后的排队、等待与分组 | 并发名额、服务重启和检查点恢复 |
| 澄清接收方与查看模拟回复 | 实际工作区读写、运行工具和正式验收 |

路由词汇、文案和项目数据在[本地示例目录](src/catalog.zh-CN.json)。[原型读取器](src/content.js)与测试共用此文件。修改说明文档不会改变可识别的名称或模型绑定。

## 维护与检查

| 在本目录内运行 | 结果 |
| --- | --- |
| `npm ci` 和 `npm run dev` | 按锁文件安装依赖并启动预览 |
| `npm test` | 运行路由和会话测试 |
| `npm run build` 和 `npm run test:sites` | 构建并检查独立演示 |

示例使用 [Lucide 调度塔图标](https://github.com/lucide-icons/lucide/blob/0.468.0/icons/tower-control.svg)。正式应用使用当前品牌设计。

[对话示例](content.zh.md) · [交互核对](design-qa.zh-CN.md)
