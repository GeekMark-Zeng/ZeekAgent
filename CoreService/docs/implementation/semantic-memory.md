# 官方 Store 语义记忆检索

[返回索引](../README.md) · [记忆事实与关键词检索](memories.md) · [任务清单](task-list.md)

D44 的服务级 settings.memory.embedding_provider_ref 已接入。它必须明确选择一个已启用的用户级 Provider，使用其独立 embedding_profile。项目配置不能覆盖该字段；未配置时 auto 使用关键词，显式 semantic 提示缺少依赖。keyword 始终不发送 embedding 请求。

语义查询复用官方 AsyncSqliteStore 的 setup、aget、aput、asearch 与 SQLite 向量扩展。权威事实仍保存在原用户/项目 namespace；可重建语义投影使用同一数据库中独立的 zeek_memory_index namespace。Provider ID 与完整 embedding profile 的摘要隔离不同索引，模型、维度或端点变化后不会混用旧向量。

第一次检索同步当前作用域缺少的投影；之后仅为变化的事实更新投影。每次 put 显式指定 index=["content"]，远端只收到正文。查询向量在本次检索的允许作用域之间复用；这层缓存随请求结束，不能跨 Provider 或配置变更复用。显式搜索的 usage 返回本次实际 embedding 用量。

调用模型前的自动记忆检索支持用户与当前项目共享 Top-K，按语义相似度排序、同分按稳定 ID 排序、正文去重。检索期间不持有业务写事务或记忆修改锁；结果返回前再次读取权威 Store，检查当前状态、版本、正文摘要和删除抑制。索引本身不能复活已删除、过期、被替代或已修改的事实。原始 Store 缺失时也不会用索引正文冒充事实。

embedding 与索引故障在显式搜索中返回错误；自动注入沿用可见诊断并继续无记忆请求的规则。配置仍引用的 embedding、提取或摘要 Provider 不能直接删除。用户清除引用后可按既有规则删除 Provider。

## 验证与后续工作

已通过 HTTP 和实际 SQLite Store 验证正文隔离、余弦排序、按需更新、共享 Top-K、一次查询向量复用、检索期间删除、Provider 模型变更后的独立索引、依赖删除保护与故障后显式关键词检索。Provider 响应使用可控传输模拟；尚未将真实远端验收标为完成。

本子项完成 I16d，自动提取、后台重建管理和陈旧投影的物理清理继续实施。逻辑删除立即影响可见结果，陈旧投影不作为可见事实。大量初始记忆的首次按需索引可能耗时，后台重建将提供独立任务入口与进度。

框架依据：[Store 语义搜索](https://docs.langchain.com/oss/python/langgraph/stores#semantic-search)、[BaseStore.aput](https://reference.langchain.com/python/langgraph.store/base/BaseStore/aput)。文档分别通过 docs-langchain 和 reference-langchain MCP 核验；SQLite 具体索引字段行为以当前锁定版本公共 API 的实际测试为准。
