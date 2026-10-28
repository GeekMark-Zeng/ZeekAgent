---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Cloudflare 官方模型列表

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [Cloudflare 接入](../../providers/cloudflare-sdk.md) · [模型发现](model-integration.md)

2026-09-15，I07h2。通过现有 POST /api/v1/providers/{id}/models/discover 接受 Job，使用 GET /jobs/{id} 查询，再通过 GET /providers/{id}/models 读取成功缓存。公共请求/响应结构不变。

请求官方账号级 GET /accounts/{account_id}/ai/models/search，使用明确的 page 和 per_page=100，凭据/账号目标在每页派发前重新校验。资料见[Cloudflare Model Search](https://developers.cloudflare.com/api/resources/ai/subresources/models/methods/list/)。LangChain 聊天类没有此列表入口，因此复用核心 HTTPX 和既有授权/大小限制，不额外引入 SDK、不调用模型或启动模型 worker。Provider 仍需合法 SDK 引用配置，聊天的实际环境检查与列表执行分开。

支持 success/result 标准响应封装。优先使用有效 result_info.total_pages；没有分页信息时继续请求到空页，不因服务器把 per_page 限制得更小而漏掉后续短页。检查页号/计数/总页数，拒绝重复页（包括重排）、同页重名、无效封装、缺失模型名称与矛盾的空页。最多 10,000 个模型和 10,000 页，所有页面共享既有响应字节预算。

只保存实际 name，不把资源 UUID 当模型 ID，不从任务标签、描述或未定义的 properties 猜测 Vision、工具、上下文窗口等能力。标准元数据保持未知，用户配置的执行 Profile 不被覆盖；同名声明仍按原有规则优先。这里不承诺任意已列模型都接受 Chat 请求。

HTTP 错误或 success=false 明确失败，公开诊断不包含上游秘密正文。刷新失败不发布半成品、不覆盖旧缓存；重复幂等请求复用同一 Job。取消读取会关闭响应体，账号在分页中途变化则在下一请求前拒绝，不能继续读取另一个账号。

21 个新场景及 12 项已有发现/Cloudflare HTTP 回归，共 33 个不同场景通过；其中四个权限用例最初因重复测试数据库夹具未执行，修正夹具后定向通过。验证包含真实服务 Job/缓存和模拟官方响应，不代表真实账号在线验收。Ruff/mypy 通过，未执行完整服务套件，见[专项测试](../../../../../CoreService/tests/api/test_cloudflare_discovery.py)。

API 保持 rc.56、151 操作/113 路径/305 Schema；此前 Cloudflare 发现返回 422，现接受为 202 Job，错误处理迁移见[兼容性记录](../../../reference/api/breaking-changes.md)。目录修订 2026-09-15.7，数量仍为 60 available / 23 pending、47 SDK；正式发布剩余仍暂估 11%–20%、6–11 开发人日（环境齐备）。
