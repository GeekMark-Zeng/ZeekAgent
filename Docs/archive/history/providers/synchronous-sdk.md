---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 同步原生 SDK 的受控传输

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md)

2026-09-15，I07m3q。部分 LangChain 集成仅实现同步 _generate/_stream。通过 docs-langchain/reference-langchain MCP 核对 [BaseChatModel](https://reference.langchain.com/python/langchain-core/langchain_core/language_models/chat_models/BaseChatModel) 的执行器回退后，服务提供线程到 worker 事件循环的 HTTP 桥接，复用原生模型执行器、SDK HTTP 客户端和核心逐请求授权。

同步线程只能在明确启用的适配器中使用；在 worker 主事件循环发起同步 HTTP 会立即失败，避免死锁。HTTP 帧仍在原事件循环读写；同一响应未消费结束时拒绝并发请求。提前关闭流会消费旧响应剩余帧后再允许新请求，不能把旧响应字节拼到下一次调用。

流数据按原有块大小传递，不等待整份内容。worker 结束时取消尚在等待的线程请求；核心取消/超时仍关闭连接并停止所属进程树。SDK 环境不是操作系统沙箱，这不扩展为任意同步网络代理；端点、方法、路径、实时凭据、请求权限继续由原受控入口决定。

新增 12 项 HTTPX/HTTPX2 场景通过，覆盖部分流立即可见、提前关闭/连续请求、主循环保护、未启用拒绝、并发拒绝及关闭释放线程；已有 SDK/原生消息回归 72 项通过，共 84 项。没有执行全服务套件，Ruff/mypy 通过；见[传输专项](../../../../CoreService/tests/integrations/test_sdk_worker_http.py)。

此阶段完成底座，尚未将任何新的 Provider 标为 available。API rc.55、151 操作/113 路径/304 Schema、目录 57 available / 26 pending 保持不变。后续按具体 SDK 接入并单独验证；正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。
