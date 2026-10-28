---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 社区聊天集成证据（ChatMoonshot 至 Tuning Engines）

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


2026-09-15 I07m3t：DigitalOcean Gradient 已通过受控原生 SDK 接通，当前边界见[说明](../../history/providers/gradient-sdk.md)；下方保留初始盘点。

2026-09-15 I07m2e：Cloudflare Workers AI 已通过受控原生 SDK 接通，当前边界见[说明](../../history/providers/cloudflare-sdk.md)；下方保留初始盘点。

2026-09-15 I07m3s：Pipeshift 已通过受控原生 SDK 接通，当前边界见[说明](../../history/providers/pipeshift-sdk.md)；下方保留初始盘点。

2026-09-15 I07m3r：AI21 已通过受控原生 SDK 接通，当前边界见[说明](../../history/providers/ai21-sdk.md)；下方保留初始盘点。

2026-09-14 I07m3m：Writer/Yutori 已由[原生接入](../../history/providers/writer-yutori-sdk.md)实现；下文是最初源码盘点，当前状态以目录及能力清单为准。

2026-09-14 I07m3l 补充：ChatInterfaze 已原生接通，已核验端点常量、原生边带和实际依赖组合，见[Interfaze 说明](../../history/providers/interfaze-sdk.md)。

2026-09-14 I07m2d 补充：1Claw Shroud 已通过类型化 Agent/上游与专用认证接通，见[网关说明](../../history/providers/shroud-provider.md)。下方保留初始接入调查。

2026-09-14 I07m3k 补充：ModelScopeChatEndpoint 已原生接通，实际发行包、上游漏报依赖与只加载聊天模块的固定版本入口见[ModelScope 说明](../../history/providers/modelscope-sdk.md)。下方保留原始调查记录。

2026-09-14 I07m3j 补充：Apertis、Amazon Nova、Sarvam 专用客户端、实际安装及流边界见[本批说明](../../history/providers/native-client-sdk.md)。下方仍为初始构造核验记录。

2026-09-14 I07m3i 补充：十种社区 SDK 的执行、实际依赖锁、消息兼容和真实环境限制见[本批说明](../../history/providers/expanded-community-sdk.md)。下方保留原始构造核验记录。

2026-09-14 I07m3h 补充：AIMLAPI、Crusoe、Featherless AI、Doubleword 原生执行、旧框架兼容和四份实际安装锁见[本批接入](../../history/providers/legacy-sdk-adapters.md)。下方保留原始目录核验记录。

2026-09-14 I07m3f 补充：ClovaX 原生接入及模块修改的进程隔离见[本批说明](../../history/providers/mistral-baseten-clova.md)；下方保留原始证据。

2026-09-14 I07m3e 补充：Nebius 的精确 SDK、原生客户端、内容兼容和 Windows 锁见[新增适配](../../history/providers/additional-sdk-adapters.md)。以下保留原始目录核验记录。

核对日期：2026-09-13。范围为 [LangChain 官方目录](https://docs.langchain.com/oss/python/integrations/chat) 的 All chat models 中 ChatUpstage 之后的 50 项：42 个发布包、8 个兼容协议条目。目录由 LangChain MCP 读取；包名、版本、依赖和导入类由 PyPI 元数据与同版本 wheel 源码只读核对。未安装依赖、未调用真实推理。

这是构造契约证据，不代表所有包能共同安装或所有模型已实测。目录能力列仅作提示，不能覆盖模型或用户声明的多模态能力。模型应接受用户配置，不应将文档示例永久固定为唯一选项。

## 原生包与构造参数

名称链接保留目录原始上游链接；包链接固定到核对版本。

| 目录名称 / 上游 | 已发布包 | 已核实导入 | 配置字段 | 约束 |
| --- | --- | --- | --- | --- |
| [ChatMoonshot](https://github.com/ArcadiaLin/langchain-moonshot) | [langchain-moonshot 0.1.0](https://pypi.org/project/langchain-moonshot/0.1.0/) | `langchain_moonshot.ChatMoonshot` | `model`; `api_key` / `MOONSHOT_API_KEY`; `base_url` / `MOONSHOT_API_BASE`；输出 `max_tokens` 或 `max_completion_tokens` | 默认 `https://api.moonshot.ai/v1`；中国区 `https://api.moonshot.cn/v1`。`thinking` 是 bool。 |
| [ChatClovaX](https://guide.ncloud-docs.com/docs/clovastudio-dev-langchain) | [langchain-naver 0.1.1](https://pypi.org/project/langchain-naver/0.1.1/) | `langchain_naver.ChatClovaX` | `model`; `api_key` / `CLOVASTUDIO_API_KEY`; `base_url` / `CLOVASTUDIO_API_BASE_URL`; `max_tokens`（别名 `max_completion_tokens`） | 默认 `https://clovastudio.stream.ntruss.com/v1/openai`；旧 `langchain-community` 集成已过时。 |
| [ChatAI21](https://docs.ai21.com/home) | [langchain-ai21 1.2.0](https://pypi.org/project/langchain-ai21/1.2.0/) | `langchain_ai21.ChatAI21` | 必填 `model`; `api_key` / `AI21_API_KEY`; `api_host` / `AI21_API_URL`; `max_tokens` | 默认 `https://api.ai21.com/studio/v1`；参数是 `api_host`，不是 `base_url`。 |
| [ChatParallel](https://docs.langchain.com/oss/python/integrations/chat/parallel) | [langchain-parallel 0.5.0](https://pypi.org/project/langchain-parallel/0.5.0/) | `langchain_parallel.ChatParallel` | `model`; `api_key` / `PARALLEL_API_KEY`; `base_url` | 默认 `https://api.parallel.ai`，无 `/v1`。源码 `ChatParallel = ChatParallelWeb`。`max_tokens` / `temperature` 被 API 忽略；`speed` 不支持结构化输出，研究模型 `lite/base/core` 支持。 |
| [ChatCloudflareWorkersAI](https://github.com/cloudflare/langchain-cloudflare) | [langchain-cloudflare 0.3.9](https://pypi.org/project/langchain-cloudflare/0.3.9/) | `langchain_cloudflare.chat_models.ChatCloudflareWorkersAI` | 必填 `model`（别名 `model_name`）；`account_id` / `CF_ACCOUNT_ID`; `api_token` / `CF_AI_API_TOKEN`（可回退 `CF_API_TOKEN`）；`max_tokens` | REST 模式要求账号与 token；另有 Worker `binding` 对象模式。端点选项 `base_url`, `ai_gateway`, `endpoint_format=workers_ai\|openai_compatible`。 |
| [ChatNebius](https://github.com/nebius/langchain-nebius) | [langchain-nebius 0.1.3](https://pypi.org/project/langchain-nebius/0.1.3/) | `langchain_nebius.ChatNebius` | `model`; `api_key` / `NEBIUS_API_KEY`; `base_url` / `NEBIUS_API_BASE`; `max_tokens` | 默认 `https://api.studio.nebius.ai/v1/`。 |
| [ChatAmazonNova](https://docs.langchain.com/oss/python/integrations/chat/amazon_nova) | [langchain-amazon-nova 1.0.1](https://pypi.org/project/langchain-amazon-nova/1.0.1/) | `langchain_amazon_nova.ChatAmazonNova` | `model`; `api_key` / `NOVA_API_KEY`; `base_url` / `NOVA_BASE_URL`; `max_tokens` / `max_completion_tokens` | 默认 `https://api.nova.amazon.com/v1`；这是 Nova API key 集成，区别于 Bedrock AWS 凭证。 |
| [ChatGradient](https://docs.digitalocean.com/products/ai-platform/) | [langchain-gradient 1.0.0](https://pypi.org/project/langchain-gradient/1.0.0/) | `langchain_gradient.ChatGradient` | `model`; `api_key` / `DIGITALOCEAN_INFERENCE_KEY`; `max_tokens` / `max_completion_tokens` | DigitalOcean Gradient serverless 模型访问 key；当前类没有 `base_url` 配置字段，`pydo.inference.Client` 负责端点。 |
| [ChatAimlapi](https://docs.aimlapi.com/) | [langchain-aimlapi 0.1.3](https://pypi.org/project/langchain-aimlapi/0.1.3/) | `langchain_aimlapi.ChatAimlapi` | `model`; `api_key` / `AIMLAPI_API_KEY`; `base_url` / `AIMLAPI_API_BASE`; `max_tokens` | 默认 `https://api.aimlapi.com/v1/`；必须显式提供真实凭证，源码默认占位 key 不能视作可用。 |
| [ChatWriter](https://dev.writer.com/home/introduction) | [langchain-writer 0.3.5](https://pypi.org/project/langchain-writer/0.3.5/) | `langchain_writer.ChatWriter` | `model`; `api_key` / `WRITER_API_KEY`; `base_url` / `WRITER_BASE_URL`; `max_tokens` | SDK `writerai`；包内 PDFParser/TextSplitter 弃用不等于 ChatWriter 弃用。 |
| [Apertis](https://docs.apertis.ai/api/sdks/langchain/) | [langchain-apertis 0.2.0](https://pypi.org/project/langchain-apertis/0.2.0/) | `langchain_apertis.ChatApertis` | `model`; `api_key` / `APERTIS_API_KEY`; `base_url` / `APERTIS_API_BASE`; `max_tokens` | 目录名 `Apertis`，实际类 `ChatApertis`。官方兼容端点 `https://api.apertis.ai/v1`。 |
| [ChatHubris](https://hubris.pw/docs/integrations/langchain) | [langchain-hubris 0.1.1](https://pypi.org/project/langchain-hubris/0.1.1/) | `langchain_hubris.ChatHubris` | 必填 `model`; `api_key` / `HUBRIS_API_KEY`; `base_url` / `HUBRIS_API_BASE`; `max_tokens` | 默认 `https://api.hubris.pw/v1`；模型必须用完整 `vendor/model`，不解析无前缀别名。 |
| [ChatInterfaze](https://interfaze.ai/docs) | [interfaze-langchain 1.0.0](https://pypi.org/project/interfaze-langchain/1.0.0/) | `interfaze_langchain.ChatInterfaze` | `model`; `api_key` / `INTERFAZE_API_KEY`; `base_url`; `max_tokens` | 包名 `interfaze-langchain`；默认模型 `interfaze-beta`，端点来自 `interfaze` SDK 常量。保留 `precontext`/reasoning 元数据需专用类。 |
| [ChatContextual](https://docs.contextual.ai/) | [langchain-contextual 0.4.5](https://pypi.org/project/langchain-contextual/0.4.5/) | `langchain_contextual.ChatContextual` | `model`; `api_key` / `CONTEXTUAL_AI_API_KEY`; `base_url`; `max_new_tokens` | 输出参数为 `max_new_tokens`，不是 `max_tokens`；默认模型 `v1`（Grounded Language Model）。 |
| [ChatCrusoe](https://docs.langchain.com/oss/python/integrations/chat/crusoe) | [langchain-crusoe 0.2.2](https://pypi.org/project/langchain-crusoe/0.2.2/) | `langchain_crusoe.ChatCrusoe` | `model`; `api_key` / `CRUSOE_API_KEY`; `crusoe_api_base` / `CRUSOE_API_BASE`; 可选 `crusoe_project_id`; `max_tokens` | 默认 `https://api.inference.crusoecloud.com/v1`；源码会用 `crusoe_api_base` 覆盖 OpenAI base，不要仅传继承的 `base_url`。 |
| [ChatOpenZoo](https://github.com/staccDOTsol/langchain-openzoo) | [langchain-openzoo 0.1.0](https://pypi.org/project/langchain-openzoo/0.1.0/) | `langchain_openzoo.ChatOpenZoo` | `model`; 可选 `api_key` / `OPENZOO_API_KEY`; `base_url` / `OPENZOO_BASE_URL`; `max_tokens` | 默认 `https://api.openzoo.fun/v1`；README 说明任何 key 值可用作标记；支持本地 `npx openzoo` 网关。 |
| [ChatPredictionGuard](https://github.com/predictionguard/langchain-predictionguard) | [langchain-predictionguard 0.3.0](https://pypi.org/project/langchain-predictionguard/0.3.0/) | `langchain_predictionguard.ChatPredictionGuard` | `model`; `predictionguard_api_key` / `PREDICTIONGUARD_API_KEY`; `max_tokens` | 使用 `predictionguard` SDK；构造类 `extra=forbid`，不能传普通 `api_key`/`base_url`；`predictionguard_input`/`predictionguard_output` 是服务附加选项。 |
| [ChatBrainiall](https://app.brainiall.com/docs) | [langchain-brainiall 0.1.2](https://pypi.org/project/langchain-brainiall/0.1.2/) | `langchain_brainiall.ChatBrainiall` | `model`; `api_key` / `BRAINIALL_API_KEY`; `base_url` / `BRAINIALL_API_BASE`; `max_tokens` | 默认 `https://api.brainiall.com/v1`。 |
| [ChatXinference](https://github.com/TheSongg/langchain-xinference) | [langchain-xinference 0.1.2](https://pypi.org/project/langchain-xinference/0.1.2/) | `langchain_xinference.chat_models.ChatXinference` | 必填 `server_url`, `model_uid`; 可选 `api_key`; 生成参数在 `**model_kwargs`（含 `max_tokens`） | `model_uid` 是已启动模型的 UID；连接既有 Xinference 服务；支持 `xinference-client`，不要求安装模型服务本体。构造时会查询认证状态。 |
| [ChatKinetica](https://github.com/kineticadb/langchain-kinetica) | [langchain-kinetica 1.3.0](https://pypi.org/project/langchain-kinetica/1.3.0/) | `langchain_kinetica.ChatKinetica` | `kdbc=gpudb.GPUdb`，或 `GPUdb.get_connection()` 从 `KINETICA_URL`, `KINETICA_USER`, `KINETICA_PASSWD` 取得连接 | 面向 SqlAssist SQL 生成；要求数据库 LLM context；没有普通 `model`/`max_tokens` 字段，拒绝 `stop`。包声明 Python>=3.10，但源码导入 `typing.override`，实际需要 Python>=3.12 或修复导入。 |
| [ChatRunPod](https://docs.runpod.io/overview) | [langchain-runpod 0.2.0](https://pypi.org/project/langchain-runpod/0.2.0/) | `langchain_runpod.ChatRunPod` | 必填 `endpoint_id`; `api_key` / `RUNPOD_API_KEY`; `api_base`; `max_tokens`; 可选 `model_name` | 默认 `https://api.runpod.ai/v2`；运行指定 serverless endpoint；`model_name` 仅元数据，不能替代 `endpoint_id`。 |
| [ChatSarvam](https://docs.sarvam.ai/api/integration/langchain) | [langchain-sarvamcloud 0.1.2](https://pypi.org/project/langchain-sarvamcloud/0.1.2/) | `langchain_sarvamcloud.ChatSarvam` | `model`; `api_subscription_key`（别名 `api_key`）/ `SARVAM_API_KEY`; `base_url`; `max_tokens` | 默认 `https://api.sarvam.ai/v1`；包名是 `langchain-sarvamcloud`。 |
| [ChatKServe](https://gitlab.com/bitkaio/langchain/kserve-provider) | [langchain-kserve 0.2.3](https://pypi.org/project/langchain-kserve/0.2.3/) | `langchain_kserve.ChatKServe` | 必填 `base_url`, `model_name`; 可选 `api_key` 或 `token_provider`; `max_tokens` | `protocol=auto\|openai\|v2`; 支持 OpenAI 与 KServe V2 inference；自部署服务，不固定远端 URL。环境 `KSERVE_BASE_URL/MODEL_NAME/API_KEY/PROTOCOL/CA_BUNDLE`。 |
| [ChatFeatherlessAI](https://github.com/featherless-ai-integrations/langchain-featherless-ai) | [langchain-featherless-ai 0.1.2](https://pypi.org/project/langchain-featherless-ai/0.1.2/) | `langchain_featherless_ai.ChatFeatherlessAi` | `model`; `api_key` / `FEATHERLESSAI_API_KEY`; `base_url` / `FEATHERLESSAI_API_BASE`; `max_tokens` | 目录 `ChatFeatherlessAI`，源码实际 `ChatFeatherlessAi`（末尾大小写不同）；默认 `https://api.featherless.ai/v1`。 |
| [ChatAbso](https://github.com/lunary-ai/langchain-abso) | [langchain-abso 0.1.3](https://pypi.org/project/langchain-abso/0.1.3/) | `langchain_abso.ChatAbso` | 必填 `fast_model`, `slow_model`; 请求直接读取 `OPENAI_API_KEY` 环境变量 | 源码固定 `http://router.abso.ai/v1/chat/completions`；忽略构造凭证字段；payload 非标准 `fastModel/slowModel`。输出字段声明不能证明已传送；当前 `_generate` 没有发送 max_tokens。未验证 HTTPS 支持。 |
| [ChatDiffbot](https://github.com/diffbot/langchain-diffbot) | [langchain-diffbot 0.1.1](https://pypi.org/project/langchain-diffbot/0.1.1/) | `langchain_diffbot.ChatDiffbot` | 同步 `client=diffbot.Diffbot(token=...)`；异步 `async_client=diffbot.DiffbotAsync(token=...)`；示例 env `DIFFBOT_API_TOKEN` | 当前为 client-only 工厂；无普通 `model`/`max_tokens` 字段。调用 Diffbot Ask RAG；client 生命周期由调用方管理。 |
| [ChatYutoriNavigator](https://docs.yutori.com) | [langchain-yutori 0.2.0](https://pypi.org/project/langchain-yutori/0.2.0/) | `langchain_yutori.ChatYutoriNavigator` | `model`; `api_key` / `YUTORI_API_KEY`（亦可 SDK 已登录凭证）；`base_url`; `max_tokens` | 默认 `https://api.yutori.com/v1`，模型 `n1.5-latest`；浏览器控制模型，图片输入与工具动作需消费端处理；可配置 `tool_set`, `disable_tools`。 |
| [ChatDoubleword](https://docs.doubleword.ai/inference-api/intro-to-doubleword-inference) | [langchain-doubleword 0.2.1](https://pypi.org/project/langchain-doubleword/0.2.1/) | `langchain_doubleword.ChatDoubleword` | 必填 `model`; `api_key` / `DOUBLEWORD_API_KEY`; `base_url` / `DOUBLEWORD_API_BASE`; `max_tokens` | 默认 `https://api.doubleword.ai/v1`；无显式 key 时可读 `~/.dw/credentials.toml`。此目录条目是实时类；Batch/Async 类有不同执行语义。Python>=3.11。 |
| [ModelScopeChatEndpoint](https://github.com/modelscope/langchain-modelscope) | [langchain-modelscope-integration 0.1.1](https://pypi.org/project/langchain-modelscope-integration/0.1.1/) | `langchain_modelscope.ModelScopeChatEndpoint` | `model`; `modelscope_sdk_token` / `MODELSCOPE_SDK_TOKEN`; `base_url`; `max_tokens` | 包名 `langchain-modelscope-integration`；源码默认 `https://api-inference.modelscope.cn/v1`；before validator 读取 `modelscope_sdk_token`，工厂应使用字段原名，不能只依赖 `api_key` alias。 |
| [ChatAppleFoundationModels](https://github.com/rajanshxrma/langchain-apple-foundation-models) | [langchain-apple-foundation-models 0.2.0](https://pypi.org/project/langchain-apple-foundation-models/0.2.0/) | `langchain_apple_foundation_models.ChatAppleFoundationModels` | 可选 `instructions`, `temperature`, `max_tokens`；不需 API key 或 endpoint/model ID | 仅 macOS26+、Apple Silicon、Apple Intelligence enabled；依赖非官方 alpha Python bindings `apple-foundation-models`。Windows 不支持。 |
| [SpendGuardChatModel](https://agenticspendguard.dev) | [spendguard-sdk 0.6.1](https://pypi.org/project/spendguard-sdk/0.6.1/) | `spendguard.integrations.langchain.SpendGuardChatModel` | `inner`, `client: SpendGuardClient`, `budget_id`, `window_instance_id`, `unit`, `pricing` | 安装 `spendguard-sdk[langchain]`；包装已构造模型，输出上限应配置在 inner；需要 sidecar gRPC/Unix socket；unit/pricing 为 protobuf 对象；不可用普通 JSON 参数直接实例化全部对象。 |
| [ChatAlephantAI](https://alephant.io/) | [langchain-alephantai 0.1.1](https://pypi.org/project/langchain-alephantai/0.1.1/) | `langchain_alephantai.ChatAlephantAI` | 构造必须显式 `api_key`, `model`; 可选 `base_url`, `session_id`, `session_name`; `max_tokens` | 当前 `__init__` 没有从 env 自动取 key，工厂需传入；端点默认来自 `alephantai` SDK；不要仅设置 `ALEPHANT_API_KEY` 后空构造。 |
| [ChatPipeshift](https://github.com/pipeshift-org/langchain-pipeshift) | [langchain-pipeshift 0.1.1](https://pypi.org/project/langchain-pipeshift/0.1.1/) | `langchain_pipeshift.ChatPipeshift` | `model`; `api_key` / `PIPESHIFT_API_KEY`; `max_tokens` | 源码固定 API base `https://api.pipeshift.com/api/v0`；当前类没有 base_url 字段。 |
| [ChatDuel](https://duelagents.com) | [langchain-duel 0.1.0](https://pypi.org/project/langchain-duel/0.1.0/) | `langchain_duel.ChatDuel` | `model`; `api_key` / `DUEL_API_KEY`; `base_url` / `DUEL_PROXY_URL`; `max_tokens` | 默认 `https://duelagents.com/v1`；默认 `duel-auto`，亦接受指定模型。 |
| [ChatNetmind](https://github.com/protagolabs/langchain-netmind) | [langchain-netmind 0.1.0](https://pypi.org/project/langchain-netmind/0.1.0/) | `langchain_netmind.ChatNetmind` | `model`; `api_key` / `NETMIND_API_KEY`; `base_url` / `NETMIND_API_BASE`; `max_tokens` | 默认 `https://api.netmind.ai/inference-api/openai/v1`；源码 docstring 尚有模板 TODO，能力需独立验证。 |
| [ChatNeuralwatt](https://neuralwatt.com) | [langchain-neuralwatt 0.1.0](https://pypi.org/project/langchain-neuralwatt/0.1.0/) | `langchain_neuralwatt.ChatNeuralwatt` | `model`; `api_key` / `NEURALWATT_API_KEY`; `base_url` / `NEURALWATT_API_BASE`; `max_tokens` | 默认 `https://api.neuralwatt.com/v1`；专用类保留能耗/碳排放元数据；SDK 存在 OPENAI_API_KEY 回退，应用应显式传服务凭证。 |
| [ChatSeekrFlow](https://github.com/benfaircloth/langchain-seekrflow) | [langchain-seekrflow 0.1.0](https://pypi.org/project/langchain-seekrflow/0.1.0/) | `langchain_seekrflow.ChatSeekrFlow` | 必填 `client=seekrai.SeekrFlow(api_key=...)`, `model_name`; 可选 `temperature`, `streaming` | 没有普通 `api_key`/`model` 构造；当前类没有 max_tokens 字段。默认 endpoint 在 seekrai SDK；需独立客户端工厂。 |
| [ChatThalam](https://thalam.ai/docs) | [langchain-thalam 0.1.0](https://pypi.org/project/langchain-thalam/0.1.0/) | `langchain_thalam.ChatThalam` | `model`; `api_key` / `THALAM_API_KEY`; `base_url`; `max_tokens` | 默认 `https://api.thalam.ai/v1`；应显式 model，继承的默认 OpenAI model 不能当服务目录默认值。 |
| [ChatGreenNode](https://github.com/greennode-ai/langchain-greennode) | [langchain-greennode 0.0.1](https://pypi.org/project/langchain-greennode/0.0.1/) | `langchain_greennode.ChatGreenNode` | `model`; `api_key` / `GREENNODE_API_KEY`; `base_url` / `GREENNODE_API_BASE`; `max_tokens` | 默认 `https://maas.api.greennode.ai/v1/`。 |
| [ChatEmpirioLabs](https://docs.empiriolabs.ai) | [langchain-empiriolabs 0.1.0](https://pypi.org/project/langchain-empiriolabs/0.1.0/) | `langchain_empiriolabs.ChatEmpirioLabs` | `model`; `api_key` / `EMPIRIOLABS_API_KEY`; `base_url` / `EMPIRIOLABS_API_BASE`; `max_tokens` | 默认 `https://api.empiriolabs.ai/v1`。 |
| [ChatKalibr](https://kalibr.systems/docs) | [langchain-kalibr 0.1.0](https://pypi.org/project/langchain-kalibr/0.1.0/) | `langchain_kalibr.ChatKalibr` | 必填 `goal`; `paths` 候选模型/配置列表；`api_key` / `KALIBR_API_KEY`; `tenant_id` / `KALIBR_TENANT_ID` | 额外要求所路由上游的凭证及对应 SDK；输出参数可放候选 path 的 params，不能统一顶层 max_tokens。`auto_register=True` 会注册 paths；不是单模型 provider。 |
| [ChatTelnyx](https://developers.telnyx.com/docs/inference/models) | [langchain-telnyx 1.0.0](https://pypi.org/project/langchain-telnyx/1.0.0/) | `langchain_telnyx.ChatTelnyx` | `model`; `api_key` / `TELNYX_API_KEY`; `base_url` / `TELNYX_API_BASE`; `max_tokens` | 默认 `https://api.telnyx.com/v2/ai/openai`。 |

## 兼容协议条目

这些条目使用已有 LangChain 客户端；不要编造独立包或类。

| 目录名称 | 客户端 | 配置 | 限制 | 官方证据 |
| --- | --- | --- | --- | --- |
| 1Claw | `langchain_openai.ChatOpenAI` | base_url=https://shroud.1claw.co/v1; model; default_headers: X-Shroud-Provider + X-Shroud-Agent-Key (agent_id:agent_api_key) | Shroud 官方要求两个自定义 headers；仅 Bearer 不符合此已核实契约。需要上游 key 已配置在 Vault，或显式 X-Shroud-Api-Key。ChatOpenAI 的 api_key 应使用非秘密占位值，真实认证在上述 headers。 | [来源](https://github.com/1clawAI/1claw-docs/blob/main/docs/agents/shroud/overview.md) |
| Auxen | `langchain_openai.ChatOpenAI` | 实例 base_url（官方示例 https://api.auxen.ai/v1/inst_xxx/v1）；api_key=auxk_...; model=auxen | model 被忽略，实例决定模型；要求实例已运行；推理 key 区别于管理 key。 | [来源](https://auxen.ai/docs/agents) |
| DaoXE | `langchain_openai.ChatOpenAI` | base_url=https://daoxe.com/v1; DaoXE API key; 账号 model; max_tokens | 基础 URL 来自 LangChain 官方目录，供应商首页确认兼容协议。 | [来源](https://docs.langchain.com/oss/python/integrations/chat) |
| FuturMix | `langchain_openai.ChatOpenAI` | base_url=https://futurmix.ai/v1; FuturMix API key; model; max_tokens | 官方模型页确认 OpenAI 兼容端点。 | [来源](https://futurmix.ai/models/gemini-3-flash-preview) |
| Snowflake Cortex REST API | `langchain_openai.ChatOpenAI` | base_url=https://<account-identifier>.snowflakecomputing.com/api/v2/cortex/v1; api_key=Snowflake PAT; model; max_tokens | 要求账户、PAT、模型权限/区域。也支持 Anthropic Messages（仅 Claude），须另配对应 base path。 | [来源](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-rest-api) |
| Synthorai | `langchain_openai.ChatOpenAI / langchain_anthropic.ChatAnthropic` | OpenAI base_url=https://synthorai.io/v1; Anthropic base_url=https://synthorai.io; Synthorai key; model; max_tokens | Anthropic SDK 自行追加 /v1/messages，不可重复拼 /v1。 | [来源](https://synthorai.io/docs/quickstart/) |
| TokenMix | `langchain_openai.ChatOpenAI` | base_url=https://api.tokenmix.ai/v1; TokenMix API key; model; max_tokens | 供应商明确存在 vision 能力；目录 multimodal false 不应硬禁用模型声明。 | [来源](https://tokenmix.ai/docs) |
| Tuning Engines | `langchain_openai.ChatOpenAI` | base_url=https://api.tuningengines.com/v1; inference key sk-te-...; model alias; max_tokens | 示例 env TUNING_ENGINES_API_KEY；不要使用 app 元数据 API URL。 | [来源](https://app.tuningengines.com/docs/getting-started) |

## 非标准工厂

- SpendGuardChatModel：inner 模型、SpendGuardClient、budget_id、window_instance_id、protobuf UnitRef/PricingFreeze；安装 spendguard-sdk[langchain]；需要 gRPC/Unix socket sidecar。输出参数交给 inner。
- ChatKalibr：goal、paths、Kalibr key/tenant、各上游凭证与 SDK；auto_register 默认 true，会注册 paths；输出参数在候选 paths 的 params 内。
- ChatKinetica：GPUdb 连接与 SQLAssist context，不是普通聊天模型 API；不应套用 model/max_tokens 表单。
- ChatDiffbot：必须构造 Diffbot / DiffbotAsync clients，并管理其释放；同步与异步表面要求对应 client。
- ChatSeekrFlow：seekrai.SeekrFlow client + model_name。
- ChatXinference / ChatRunPod / Auxen：分别要求已部署的 model_uid / endpoint_id / instance URL 与凭证。

## 依赖与平台证据

以下最新发布包要求旧 LangChain 分支，应通过真正实现的隔离环境或已验证协议适配执行，不能与 Core 1.x 直接强行合并依赖。

- `langchain-ai21 1.2.0`：langchain-core >=0.3,<0.4。
- `langchain-aimlapi 0.1.3`：langchain-core >=0.3,<0.4。
- `langchain-writer 0.3.5`：langchain-core >=0.3,<0.4。
- `langchain-contextual 0.4.5`：langchain-core >=0.3,<0.4。
- `langchain-predictionguard 0.3.0`：langchain-core >=0.3,<0.4。
- `langchain-xinference 0.1.2`：langchain-core >=0.3,<0.4。
- `langchain-runpod 0.2.0`：langchain-core >=0.3,<0.4。
- `langchain-featherless-ai 0.1.2`：langchain-core >=0.3,<0.4。
- `langchain-abso 0.1.3`：langchain-core >=0.3,<0.4。
- `langchain-modelscope-integration 0.1.1`：langchain-core >=0.3,<0.4。
- `langchain-pipeshift 0.1.1`：langchain-core >=0.3,<0.4。
- `langchain-duel 0.1.0`：langchain-core >=0.3,<0.4。
- `langchain-netmind 0.1.0`：langchain-core >=0.3,<0.4。
- `langchain-seekrflow 0.1.0`：langchain >=0.3.21,<0.4（间接限定旧 core）。

- `langchain-doubleword 0.2.1` 要求 openai>=2,<3；`langchain-parallel 0.5.0` 与 `langchain-telnyx 1.0.0` 要求 openai<2，当前版本不能共同解算。
- RunPod 要求 httpx<0.28，Parallel 要求 httpx>=0.28.1。
- Apple Foundation Models：macOS26+、Apple Silicon、Apple Intelligence enabled；Windows 不可运行，且依赖非官方 alpha Python bindings。
- Kinetica 声明 Python>=3.10，但源码导入 typing.override，实际需 Python>=3.12 或修复导入。Doubleword 明确要求 Python>=3.11。

## 不确定项与需如实暴露的状态

- Abso 0.1.3 固定明文 HTTP endpoint，直接读取全局 OPENAI_API_KEY，忽略构造凭证字段；本次没有找到可信 HTTPS 契约。应显示真实 transport/readiness 限制，不可原样当作安全凭证传输路径。见 [源码上游](https://github.com/lunary-ai/langchain-abso) 和 [发布物](https://pypi.org/project/langchain-abso/0.1.3/)。
- Interfaze / AlephantAI 的默认 endpoint 来自各自依赖 SDK 常量；初始盘点未读取常量。I07m3u 已实际安装 alephantai 0.1.0 并确认 https://ai.alephant.io/v1；原生显式构造与受控调用见 [AlephantAI 接入](../../history/providers/alephant-sdk.md)。
- 没有做真实推理或判定任何服务永久停服；临时 DNS/抓取失败不能等同 deprecated/dead。42 个包均有发布元数据与源码。
- Native SDK 的真实协议/平台限制需要准确报错；目录 multimodal false 不应变为全 provider 的能力硬限制。

验证：只读核对目录、42 个 PyPI 发布元数据与 wheel 源码、8 个协议官方页面；仅新增证据文档，未运行代码测试或完整测试套件。
