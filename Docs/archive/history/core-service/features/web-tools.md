---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 网络抓取与搜索

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

新接受 Run 的工具版本 8 注册 `web_fetch`、`web_search`、`read_artifact`；旧版本 Run 不自动增加工具。它们受冻结与当前配置的 allowed_tools 交集、运行代次、取消和引导约束；不依赖工作副本，Plan 也可使用。服务代发 HTTP 不等同允许隔离 Shell 任意访问宿主网络，容器执行仍由 I11 承接。

## 请求与授权

`web_fetch` 接受绝对 HTTP(S) URL。拒绝 URL 内嵌账号密码、空白、IPv6 zone ID 及含糊路径；以规范化完整 URL、用途、私网标记和响应限额形成操作指纹。普通目标首次原生审批，可保存会话、项目或用户范围的精确 Grant；撤销后下次派发重新审批。重定向不自动跟随，每跳单独登记、授权，已完成跳的收据复用且保留原生中断次序。

默认仅连接解析出的公网地址；连接使用已经检查的 IP，TLS/SNI 与 Host 仍保留原始主机名，避免再次 DNS 解析引入目标替换。模型给出 `allow_private=true` 只会提出高危逐次审批，不能自行获得私网权限，也不能记住这种授权。未指定该选项时，即使普通 URL 已批准，也不允许解析到私网地址。

`web_search` 使用用户/项目 `settings.search` 的 provider、credential_ref、enabled。默认 Tavily，Brave 可选。个人配置中启用的搜索目标及用途视为明确配置授权；项目引入不同目标或凭据时逐次确认。目标或凭据引用发生变化需下一轮重新冻结，禁用和凭据撤销在实际派发前生效。密钥使用独立 `search_api_key`，不沿用模型密钥。

```yaml
settings:
  search:
    provider: tavily
    enabled: true
    credential_ref: credential_replace_with_created_id
  web:
    max_response_bytes: 4194304
    preview_chars: 2000
    max_redirects: 5
```

web 限额是服务启动配置；每个 Run 冻结当前值。单次 HTTP 最长 30 秒，完整请求还受冻结 tool_timeout_seconds 约束；不计入等待审批的时间。服务不接受远端压缩响应，要求 identity 编码以在解压前限定内存；没有隐式重试、环境代理或 cookie 会话。Tavily/Brave 的固定端点不跟随重定向，不把搜索密钥发往结果页面。

## 输出、产物与用量

抓取结果默认向模型返回 2000 字符预览。HTML 转为纯文本，不执行脚本、不加载链接或内嵌资源；完整文本或二进制保存为不可变 Artifact。搜索保存完整 JSON，并返回有界结果摘要。两者都有稳定 Operation 收据和产物事件，工具消息引用进入 Run 产物列表和导出冻结范围。

`read_artifact` 按字符偏移读取当前会话拥有的 UTF-8 文本/JSON，默认 2000 字符、单页最多 16384 字符，返回全文摘要、总字符数和下一页位置。读取前校验所有权及完整内容摘要；不凭任意全局 ID 读取其他会话或导入包。

搜索次数与 Provider 返回的 credits 单独展示，未知 credits/金额保留 null，不猜测价格、不混入模型 token。错误或取消后的账单用量记为不可得；中断未确认的请求不能静默重新派发。

## 复用与验证边界

Tavily 使用 `langchain-tavily==0.2.18` 的原生 `TavilySearch` 和公开 `api_wrapper` 扩展点。适配已通过实际原生工具调用测试，包含参数、空结果、Provider 用量和密钥传输；不引入 Deep Agents。Brave 使用固定官方 API 的异步薄适配，共用受控传输，因此不需要安装 langchain-community。`brave` extra 保留为空以兼容此前安装命令。

依据：[Tavily API 参考](https://reference.langchain.com/python/langchain-tavily/tavily_search/TavilySearch)、[Brave 官方请求契约](https://api-dashboard.search.brave.com/api-reference/web/search/get)、[HTTPCore 自定义网络后端](https://www.encode.io/httpcore/network-backends/)、[HTTPX 传输扩展](https://www.python-httpx.org/advanced/transports/)。LangChain 两个 MCP 的查询和已安装原生实现用于核验扩展点与中断语义。

已验证原生模型调用、审批续跑、重定向顺序、拒绝/撤销、无工作区 Plan、搜索凭据、全文分页和产物下载；网络测试使用模拟传输和真实 HTTPCore 协议栈的模拟网络后端，没有调用付费搜索账号，也不宣称真实外部服务已联调。
