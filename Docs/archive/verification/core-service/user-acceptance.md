---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 用户执行的发布验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [候选版交付](../../history/releases/core-service/rc2.md) · [任务清单](../../history/core-service/implementation.md) · [能力清单](../../overview/current-capabilities.md)

适用版本：0.1.0rc2；设计 API：1.0.0-rc.67；目录修订：2026-09-16.15。代码、自动化测试和实际账号/设备验收分别记录。本页用于当前环境无法执行的验收，不把尚未实现的功能移交用户开发。

Windows x64 的旧版升级、真实 HTTP 资源读写、停止/重启和离线数据库恢复已在 rc1 基线验证；rc2 追加独立安装和编码增强验证，见[rc2 结果](../../history/releases/core-service/rc2.md)。Linux/macOS、Windows 符号链接权限、真实系统钥匙环、Docker、供应商账号、真实 OAuth/Gist/搜索及 Apple/Sidecar 尚需下面的验收。旧基线完整自动化结果见[发布回归](release-regression.md)。

## 开始前

从候选版分发目录取得 wheel、sdist、requirements.lock.txt、SHA256SUMS、文档和发布清单。先核对文件摘要；保留原生产数据，所有破坏/恢复测试只用新建的验收目录与临时项目。记录具体操作系统版本、CPU 架构、Python 版本、构建摘要和实际 SDK 引用。

Windows PowerShell：

~~~powershell
Get-FileHash .\zeekagent_core-0.1.0rc2-py3-none-any.whl -Algorithm SHA256
uv venv .acceptance --python 3.12
uv pip install --python .acceptance\Scripts\python.exe -c requirements.lock.txt .\zeekagent_core-0.1.0rc2-py3-none-any.whl
uv pip check --python .acceptance\Scripts\python.exe
.acceptance\Scripts\zeekagent.exe --version
.acceptance\Scripts\zeekagent.exe --data-dir .\acceptance-data --port 8765
~~~

macOS/Linux：

~~~sh
shasum -a 256 zeekagent_core-0.1.0rc2-py3-none-any.whl
uv venv .acceptance --python 3.12
uv pip install --python .acceptance/bin/python -c requirements.lock.txt ./zeekagent_core-0.1.0rc2-py3-none-any.whl
uv pip check --python .acceptance/bin/python
.acceptance/bin/zeekagent --version
.acceptance/bin/zeekagent --data-dir ./acceptance-data --port 8765
~~~

Linux 也可使用 sha256sum。下文的 zeekagent 指该环境内的命令，不要误用另一个已安装版本。模型 SDK 和 sandbox extra 在实际需要时显式安装；常驻服务不自动下载模型权重/镜像。

## 验收矩阵

| 编号 | 环境 | 当前人工结果 | 通过标准 |
|---|---|---|---|
| UA01 | Windows x64、macOS x64/arm64、Linux x64 | Windows 基础安装/升级已验证；其余待执行 | 能安装、启动、读写资源、断开客户端继续、重启保留数据 |
| UA02 | 各平台系统钥匙环/无钥匙环场景 | 待执行 | 密文存储、重启使用、撤销阻止请求；无钥匙环明确失败，env 引用仍可用 |
| UA03 | 本机 Docker 兼容 Linux 引擎 | 待执行 | 隔离/网络权限/超时/取消及回收生效，缺依赖不退回本机 |
| UA04 | 真实 Provider/embedding 或本地模型服务 | 待执行 | 按具体模型核对输入、工具、Schema、思考、用量、错误和取消 |
| UA05 | 实际云项目与身份 | 待执行 | 身份来源正确、短期凭据刷新/撤销、目标冻结与重新激活有效 |
| UA06 | Tavily/Brave 与 HTTP 网页 | 待执行 | 真实搜索/抓取及网络权限可用，缺凭据/远端错误明确报告 |
| UA07 | 外部 MCP 三传输及 OAuth | 待执行 | 工具发现/调用/提问/刷新/重连/权限撤销和回收有效 |
| UA08 | GitHub 测试账号 | 待执行 | 预览绑定实际公开 Gist，未知结果核对后恢复，不重复创建 |
| UA09 | 各平台 Git/非 Git 项目、符号链接权限 | 待执行 | 副本/分叉/审核应用保真，冲突与越界链接不覆盖原项目 |
| UA10 | 各平台备份/恢复与中断 | Windows 基础演练已验证；其余待执行 | 原生 Store/检查点/历史保留，未知效果不自动重放 |
| UA11 | Apple Silicon/macOS 26+ | 待执行 | 实际框架、模型可用性和外部工具执行桥接通过 |
| UA12 | Kalibr 租户及 SpendGuard Unix Sidecar | 待执行 | 冻结路由、真实预留/结算/拒绝与失联回收通过 |
| UA13 | 项目维护者 | 待确认 | 确定项目许可、发布平台范围并签署验收结论 |
| UA14 | 用户选择的真实编码模型 | 用户明确自行执行 | 同模型条件下运行基线/增强任务集，保留自动结果与人工代码审查 |

## UA01：安装与核心 API

服务保持运行，另开终端检查：

~~~sh
curl http://127.0.0.1:8765/api/v1/health
curl http://127.0.0.1:8765/readyz
curl http://127.0.0.1:8765/api/v1/capabilities
curl http://127.0.0.1:8765/api/v1/provider-integrations
curl http://127.0.0.1:8765/openapi.json
~~~

Windows 使用 curl.exe。health 的 service_version 应为 0.1.0rc2，storage 为 ready；readyz 为 200，目录应有 83 项。运行时 OpenAPI 应包含 151 个业务操作/113 条路径；不能要求生成器内部 Schema 数与设计的 315 完全相等。

以下为 rc.69 源码的新流程；旧 rc2 安装包不包含它。先通过 UA04 配置模型，再在 PowerShell 创建临时项目与首轮会话：

~~~powershell
$api = "http://127.0.0.1:8765/api/v1"
New-Item -ItemType Directory -Force .\acceptance-project
$workspace = Invoke-RestMethod -Method Post -Uri "$api/workspaces" -Headers @{"Idempotency-Key"="acceptance-workspace"} -ContentType "application/json" -Body (@{root_path=(Resolve-Path .\acceptance-project).Path;name="Acceptance"} | ConvertTo-Json)
$first = @{workspace_id=$workspace.id;execution_mode="trusted_local";input=@{content_blocks=@(@{type="text";text="Describe the project."})}}
$started = Invoke-RestMethod -Method Post -Uri "$api/sessions" -Headers @{"Idempotency-Key"="acceptance-session-v2"} -ContentType "application/json" -Body ($first | ConvertTo-Json -Depth 8)
$session = $started.session
$session.title
$started.run.run_id
Invoke-RestMethod "$api/sessions/$($session.id)"
~~~

其他系统发送相同 JSON；root_path 使用该机器的真实绝对目录。相同 Idempotency-Key/内容应回放相同资源，不产生副本；修改资源使用最新响应 ETag 作为 If-Match，旧版本返回 412。

创建响应应含临时标题、首轮 Run 与 title_job_id；首轮先正常回复，GET jobs/{title_job_id} 跟踪后台标题及用量，GET session 核对正式标题，空会话/自填标题请求应拒绝；首条不要重复 POST turns。断开客户端再读取 Run，任务应继续。取消与排队按各自入口操作；同会话不同时运行两个主任务，另一个会话可并行。停止服务后再次以相同 data-dir 启动，历史及记忆仍可读回。SSE 首次 run_id 订阅应回放；重连 Last-Event-ID 优先，过期返回 410 并可从快照恢复问题/输入/审批。

跨平台搜索应使用随包 ripgrep 15.2.0 并通过校验；测试中文目录、空格路径、忽略规则。发送不允许的 Origin/Host 应被拒绝；需要浏览器访问时只添加准确的本机 allowed-origin，不能用 *。

## UA02：凭据

按 [凭据模型](../../../reference/api/api-models.md#credentialcreate)创建两类测试凭据：系统钥匙环值和环境变量引用。系统钥匙环根密钥留在系统设施，配置仅保留引用，GET 不返回秘密值。关闭并重开服务后调用测试端点；撤销凭据后确认下一次请求被拒绝。

在没有可用钥匙环的环境中，创建/使用相应密文凭据应有明确诊断，不应生成明文备选文件；由服务进程继承的环境变量引用仍可用。轮换环境变量须改变服务实际可见的变量来源，不能只修改另一个终端后假定已运行进程能看到。不要提交密钥、令牌或登录缓存。

## UA03：Docker 隔离

安装 wheel 的 sandbox extra，运行 zeekagent-sandbox status；再显式 prepare 所需 Linux 镜像。依[容器配置](../../history/core-service/features/containers.md)保存不可变 image ID 并重启。创建 execution_mode=isolated 的会话。

在验收项目执行读写、受限 Shell、隔离 stdio MCP；确认只挂载该副本，原项目、用户数据目录和 Docker socket 不可访问。验证只读根目录、非 root、资源限制、超时及取消；取消后容器与子进程不残留。批准域名可以访问；未授权域名/私网目标拒绝，撤销后不能继续请求。容器引擎停止或镜像缺失时明确失败，不能回退到宿主 Shell。

有源码测试环境时，可运行真实容器组：

~~~powershell
$env:ZEEK_TEST_SANDBOX_IMAGE="sha256:replace_with_the_real_image_id"
uv run --locked --extra sandbox pytest tests/integrations/test_container_external.py -q
~~~

非默认本机 socket 可配置 ZEEK_TEST_SANDBOX_ENDPOINT。V1 没有 Python/JS 工作流代码节点，不把该能力列入本次验收。

<a id="ua04模型与能力"></a>

## UA04：模型与能力

使用[逐 Provider 矩阵](../provider-acceptance.md)记录真实结果。内置 SDK 先在该平台 validate/install；缺少平台锁时显式 resolve 到新文件、审核后 install，返回引用填写到 ProviderDefinition.sdk_runtime_ref。模型权重/服务端部署由用户自行准备，不由安装命令隐式下载。

创建 env/keyring 凭据后，按[模型配置](../../history/core-service/features/model-integration.md)创建 enabled=true 的 Provider。自定义三协议可以省略 integration_id；其他类型按[能力目录](../../overview/current-capabilities.md#providers)填写专用选项、明确 base_url、模型及真实能力。不能把目录静态“不支持图片”当成模型硬限制，也不能凭勾选保证远端一定接受。

依次完成：

1. POST providers/{id}/tests，GET jobs/{id} 直到终态；必须检查 result.valid，Job 成功不等于端点验证成功。配置真实 embedding 时单独测试 embedding，不同时传聊天 model_ref。
2. 显式 models/discover 后查看结果；不支持管理端模型发现的类型应明确拒绝。普通 GET 模型列表不应产生远端请求。
3. 创建一轮真实对话，检查正文、SSE、finish 状态和 usage；不返回用量的端点应显示未知，不能填零。
4. 请求读取验收项目中的指定文件，确认模型输出工具参数、核心执行一次，再将结果送回模型。需要审批时多客户端只有第一个有效答复生效。
5. 模型支持时上传图片并在输入中引用 Artifact；切换不支持图片的模型应有兼容性诊断，原历史保留。用两档 reasoning_effort 验证请求和远端响应；未配置时用端点默认，不能伪造未公开思考。
6. 测试支持的结构化输出；设置 context_window_tokens 与 max_output_tokens，核对输入/输出共享窗口和压缩/超限诊断。旧 max_input_tokens 与总窗口不能同时配置。
7. 在途取消、无效模型、错误密钥、限流/远端错误、凭据撤销与轮换；确认不会隐藏错误或把不确定效果当成功。修改目标后旧运行不能改投新目标。
8. 用真实中文/英文偏好和项目事实测试关键词/embedding 记忆，删除后不再自动注入；启用自动提取/摘要时核对真实模型产出质量和原始历史保留。

工具、图片、思考和 Schema 不适用时填写具体模型/SDK/协议原因。Apple、Kinetica 等特殊路线不承诺通用 token 流；按相应接入页的真实语义验收。

## UA05：云身份

按[身份模式表](../../history/providers/cloud-identity.md)分别记录 Azure、Vertex、Bedrock、Databricks，OCI/Watsonx 按其专用接入页。AzureChatOpenAI 的云身份必须额外安装 Azure 身份运行环境并设置 cloud_identity.sdk_runtime_ref。

使用低权限测试项目，确认实际 tenant/project/region/workspace/compartment 与配置一致。验证短期凭据到期前后两次请求、权限撤销、账户/profile 轮换、目标重新激活，以及取消认证进程后的回收。Google ADC 不得覆盖显式项目；AWS 使用真正签名；Databricks profile 指向另一工作区应失败。托管/工作负载身份须在相应云宿主执行；本机 SDK 模拟不能替代这些结果。

服务不负责首次交互登录、部署创建或角色授权，不弹出登录窗口。配置/profile 是受信任本机来源；只记录身份类型及脱敏目标，不导出其秘密内容。

## UA06：搜索与抓取

按[网络工具说明](../../history/core-service/features/web-tools.md)配置 Tavily，再以 Brave 重复。验证中文/英文问题产生实际来源链接，抓取公开 HTTP 页面时内容完整且受大小限制。缺凭据、错误密钥、权限拒绝、HTTP 错误与重定向到未授权目标必须明确失败；模型 token 与搜索费用不得混记。

## UA07：MCP 与 OAuth

按[MCP 连接](../../history/core-service/features/mcp-connections.md)与[OAuth](../../history/core-service/features/mcp-connections.md)配置真实 stdio、Streamable HTTP、legacy SSE 服务。发现工具后完成一次有可验证返回值的调用；开关工具、修改 Schema、发送 elicitation、断开再连、重启核心服务，核对目录更新与问题恢复。

OAuth 在测试授权服务器上验证 metadata/DCR、授权码+PKCE、回调、刷新、撤销和重新授权；使用真实系统钥匙环时确认令牌不出现在配置与 API 回读中。Plan 与普通子 Agent 不能通过远端“只读”声明绕过 MCP 限制。隔离 stdio 再执行 UA03，不把本机启动当作容器成功。

## UA08：Gist 分享

仅使用可公开的测试对话与文本产物。创建预览，逐项核对冻结的内容、公开可见性、附件排除列表及额度；再显式提交发布。会话之后增加消息，不应改变已冻结发布内容。同一预览重复提交应返回同一 Job。

在远端已接受、客户端尚未收到结果时断网，核对 Job Operation。使用 GitHub 实际结果完成核对；只有确认未执行才可重派发，已成功的 Gist 回填原结果。检查 Gist 正文与预览一致后自行删除测试 Gist。secret Gist 也不是私密存储；本服务默认公开。

## UA09：文件、Git 与权限

创建含未提交改动、未跟踪文本、二进制、重命名、空目录和执行位的临时 Git 项目，再对非 Git 项目重复。创建副本/分叉后比较实际字节与所选消息快照。审核期间主动修改原目录，同文件冲突应暂停，不能覆盖新改动；分文件/整批接受及拒绝应符合预览。

在允许符号链接的平台启用相应权限，验证越界链接、替换目标和循环链接不能逃逸。workspace_full 对工作区内文件授权按已确认语义执行，不增加额外高危确认；原目录应用、外部文件和 Git 写入仍遵守各自契约。接受变更不自动 commit/push；使用明确用户命令向临时远端完成提交、推送和拉取，再核对未知结果不会重复写入。

## UA10：备份、重启与恢复

仅对测试 data-dir 操作。先创建会话、事实记忆和含原生检查点的真实 Run；分别在工具等待审批、已发起工具、已接受队列时中断进程。重启后排队任务可恢复；未知外部效果必须核对，不能自动重做。确认关客户端和取消 Run 是不同操作。

正常停服后：

~~~sh
zeekagent database --data-dir ./acceptance-data backup
zeekagent database --data-dir ./acceptance-data validate /absolute/path/to/backup
zeekagent database --data-dir ./acceptance-data restore /absolute/path/to/backup
zeekagent database --data-dir ./acceptance-data status
~~~

审阅报告中的文件、配置、凭据及外部效果差异。restore_id 使用返回的 report.restore_id，review_digest 使用该报告当前值：

~~~sh
zeekagent database --data-dir ./acceptance-data activate --restore-id ACTUAL_ID --review-digest ACTUAL_DIGEST
~~~

重新启动，核对会话、记忆、检查点保留；数据库恢复不会回滚项目文件或外部效果，任务仍按恢复契约处理。恢复中断时依[恢复说明](../../history/core-service/features/database-restoration.md)使用 recover finish 或 rollback，不能手工删除恢复日志绕过审核。升级前保存旧 wheel/依赖锁和备份；回滚必须使用旧版可读的备份，不能直接让旧服务打开较新 Schema。

## UA11：Apple 本机框架

需要 Apple Silicon/macOS 26+ 和实际可用的 Apple Intelligence 模型。按 [Apple 验收步骤](../../history/providers/apple-sdk.md#mac-验收步骤)安装固定依赖，验证可用性、完整对话、外部工具审批/续轮、Schema 和取消。当前绑定为文本、完整响应；图片和 reasoning_effort 应明确诊断，不把不支持的输入静默丢弃。

## UA12：包装型服务

Kalibr 使用真实 tenant/goal/candidate，确认只选择本地冻结候选；不自动注册、埋点或同步 AGENTS。修改候选的目标/凭据后旧运行必须重新校验。

SpendGuard 使用真实 Unix socket Sidecar，验证握手、CONTINUE/STOP/DEGRADE/审批拒绝、预留与结算、失联和强制终止后的 TTL 回收。按[包装配置](../../history/providers/model-wrappers.md)记录原始用量与外部估算；不能把原生 SDK 方法替身测试写成 gRPC Sidecar 通过。此接入不重新引入全服务 V1 硬预算。

## UA13：发布确认与记录

维护者确认项目自身许可/版权声明、拟声明支持的平台与供应商，并保留[第三方来源](../../../reference/third-party.md)。未验收的组合必须保持“未验收”，不能将 available 解释成该账号/端点已经验收。

每项记录：

| 字段 | 填写内容 |
|---|---|
| 编号/执行人/日期 | UA 编号及执行信息 |
| 构建 | Git 源码提交、wheel SHA-256、包/API/目录版本 |
| 环境 | OS/架构/Python/容器或 Sidecar 版本 |
| 目标 | Provider、模型、SDK 引用、脱敏项目/身份类型 |
| 步骤 | 实际请求/命令与前置配置，不含秘密 |
| 结果 | 预期、实际、通过/失败/不适用及理由 |
| 证据 | 脱敏日志与相关 Run/Job/Operation ID |
| 处置 | 缺陷、重新验证结果、签署人 |

本页全部适用项取得结果后，维护者决定正式发布。当前交付为候选包；没有在此任务中向包仓库、GitHub Release 或生产环境发布。


## UA14：编码行为与上下文增强

按[编码评测手册](../../history/core-service/features/coding-evaluation.md)执行六题任务及你自己的实际仓库任务。保持模型版本、思考强度、工具、权限和记忆条件一致；保存 baseline/enhanced/compare 报告、构建标签和失败原因。检查 Context 分项、项目简报来源、Skill 按需加载，并人工审阅根因修复、兼容性、测试质量和最终报告真实性。工程自动化通过不等于真实模型质量通过，不预填效果分数。
