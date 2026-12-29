# Example conversations

[简体中文](content.zh.md)

[Demo](README.md) · [Visual checks](design-qa.md)

Begin with the initial payment release example. Send one message at a time, read the reply and expand the receiving work order. The prototype recognizes names from a [local fixture](src/catalog.zh-CN.json). The Chinese phrases below match its vocabulary exactly.

## Does opening a row change the recipient?

Expand `order-service`, then send “Ask api-gateway to check callbacks”. The extra instruction appears in `api-gateway` only. The composer still addresses HyperAgent.

## Separate the worker and coordinator models

| Action | Expected change |
| --- | --- |
| Send `让网关下一轮用 DeepSeek Chat，权限改为只读` to request DeepSeek Chat for the gateway’s next run and read-only access | The gateway shows Zeek Coder for the current run, DeepSeek Chat for the next one and read-only permission |
| Open the coordinator model menu by the composer, search for DeepSeek Chat and select it | Future coordination uses the selection. Earlier replies still show Qwen3-32B. Existing worker settings do not change together |

## Resolve two possible recipients

1. Send `让支付项目核对退款` to request a refund check from the payment project. The demo offers `payment-core` and `payment-sandbox` and leaves the instruction undispatched.
2. Reply `支付主线` to select the payment mainline. Only `payment-core` receives the original request, once.

This example uses [local phrase matching](src/routing.mjs). See [production coordination](../../docs/architecture/coordination.md) for intent analysis and dispatch conditions.
