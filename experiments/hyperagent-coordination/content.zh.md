# 示例对话

[English](content.md)

[原型](README.zh-CN.md) · [视觉检查](design-qa.zh-CN.md)

从「支付链路联合验收」的初始状态开始。每次发送一句，观察对话中的答复，再到「工作区状态」核对接收方。以下名称来自[演示数据](src/catalog.zh-CN.json)。

## 展开工单会不会改变接收方

先展开 `order-service`，再发送「让网关核对回调」。展开 `api-gateway` 可看到补充指令，订单工单没有收到这条补充。输入框始终发给 HyperAgent。

## 区分工作区模型与协调模型

| 操作 | 预期变化 |
| --- | --- |
| 发送「让网关下一轮用 DeepSeek Chat，权限改为只读」 | 网关详情保留当前执行模型 Zeek Coder，下轮为 DeepSeek Chat，有效权限显示工作区只读 |
| 打开输入框旁的「协调模型」，搜索并选择 DeepSeek Chat | 后续协调使用该选择，旧回复仍显示当时的 Qwen3-32B。不会批量修改工单设置 |

## 遇到两个同名候选

1. 发送「让支付项目核对退款」。原型列出 `payment-core` 和 `payment-sandbox`，并提示尚未派发。
2. 回复「支付主线」。仅 `payment-core` 收到一次最初的退款核对要求。

这里按[本地词表匹配](src/routing.mjs)。真实意图分析和派工条件见[协调架构](../../docs/architecture/coordination.zh-CN.md)。
