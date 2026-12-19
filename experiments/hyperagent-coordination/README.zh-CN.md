# HyperAgent 交互原型

[English](README.md)

[回到 ZeekAgent](../../README.zh-CN.md) · [正式应用指南](../../docs/guides/hyperagent.zh-CN.md)

这个独立的 Vite 示例使用本地数据。左侧与 HyperAgent 对话，右侧查看工作区状态。选中工单不会改变输入框的接收者。

可以让网关核对回调。切换协调模型后，查看工作区工单自己的执行模型。再试一个有歧义的工作区名称，观察澄清过程。原型中的操作不会授权桌面应用执行任务。

| 在本目录内运行 | 结果 |
| --- | --- |
| `npm ci` 和 `npm run dev` | 按锁文件安装依赖并启动预览 |
| `npm test` | 运行路由和会话测试 |
| `npm run build` 和 `npm run test:sites` | 构建并检查独立演示 |

示例使用 [Lucide 调度塔图标](https://github.com/lucide-icons/lucide/blob/0.468.0/icons/tower-control.svg)。正式应用使用当前品牌设计。

[对话示例](content.zh.md) · [交互核对](design-qa.zh-CN.md)
