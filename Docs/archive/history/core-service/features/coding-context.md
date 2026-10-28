---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 编码行为与上下文增强

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

用户于 2026-09-16 授权补强默认开发规范、项目简报、专项 Skill 与真实任务评测。目标是提升可观察的任务完成质量，不以固定 token 数作为验收门槛；服务自动化测试不等于模型任务成功率。

## CE01：输入统计口径

Context.diagnostics 中 context_token_estimate 保留原字段，新增 system_tokens、conversation_tokens、tool_names、tools_parameter_present、accounting_scope。system 与 conversation 相加等于 message_tokens；工具和 response_format 另外计入总估算。多请求批次按实际组数累计，不把 Provider 缓存/计费用量混入本地估算。

tools_parameter_present=false 表示观察器未收到工具参数，不代表实际网络请求一定没有工具；true 与空 tool_names 则表示观察到的参数没有具名工具。需结合具体 Provider 请求核对。图片仍为固定估算，不宣称计费精确。

当前测试：15 项上下文限额/诊断回归通过。API 路径/Schema 不变，新增内容均在原有开放的 diagnostic.details 中，不移除旧键。

## 后续阶段

CE02 增强版本化七角色规范；CE03 项目简报采用有界只读数据与来源记录；CE04 按需 Skill 复用现有分层覆盖；CE05 独立编码任务集与显式模型评测。阶段结果随实现补充，不预先宣称效果提升。

## 框架依据

经 docs-langchain 与 reference-langchain 核对，使用 LangChain ModelRequest.system_message/content_blocks 与 override 的官方中间件扩展点。保留 StateGraph + create_agent，不引入 Deep Agents。

- https://docs.langchain.com/oss/python/langchain/middleware/custom#dynamic-prompt
- https://reference.langchain.com/python/langchain/agents/middleware/types/ModelRequest


## CE02：版本化执行规范

七个内置角色使用 zeek.coding/1。Build 补齐代码/调用方探索、保护用户改动、根因修复、工具分页、失败诊断、必要验证、委托边界、完成标准和外部操作授权；其他角色具有各自检查与输出标准。普通问候明确直接回复，不额外制造开发任务。

规范仍通过 AgentDefinition 保存并在接受 Run 时冻结，后续升级不改写已接受运行的提示词；显式自定义提示词继续覆盖内置规范。新规范没有扩大工具权限。26 项角色 API、真实模型请求投影、冻结及 Skill 运行回归通过；这是执行契约验证，尚不是模型任务成功率评测。

锁定依赖下，Build 角色正文为 2,996 字符，LangChain 近似估算约 754 token；这不包含通用系统提示、工具定义、Skill 目录、项目规则、记忆和对话。其他角色分别约 391–443 token。数字只说明静态角色规范的体积，完整输入以实际 Context 分项为准，不把 20–30k 作为质量目标。


## CE03：有界项目与环境简报

新接受 Run 使用内部执行版本 34。非纯问候且有允许的副本读取能力时，在实际模型调用前读取根目录、受控清单文件及可用的只读 Git 状态。区分宿主 OS 与实际执行 OS、容器 /workspace 与文件工具副本根、Shell 默认选择与未探测的安装状态；Git 工作副本报告实际 detached 状态，不猜原项目分支。

根目录最多枚举 256 项、展示 32 项；只读取明确清单（单文件 16 KiB），只提取项目名称、工具配置/脚本名称，绝不注入脚本正文或读取 .env。读取前后复核同一工具权限，复用现有防链接、身份、取消及隔离 Git 读取；不运行项目命令。JSON 数据不构成指令或授权。简报预算为输入额度的 1/8、剩余空间与 768 token 的最小值，整项省略并标识截减，空间不足或无权限时可诊断省略。

Context.diagnostics 的 project_brief 保存实际进入模型的 snapshot 与 block_digest；各清单附真实字节 SHA-256。模型没有收到的块不会记为已注入；无需为读取 Context 再访问项目。旧 Run（版本 <34）不增加简报。

13 个不同场景通过，包含真实模型输入/来源读回、权限拒绝与读取中撤销、清单变化、大文件/预算边界、问候/图片以及真实 Git 副本状态；没有新增 HTTP 路径或 Schema。


## CE04：随包开发 Skill

新增五项：zeek-debugging、zeek-code-review、zeek-api-changes、zeek-data-migrations、zeek-verification。复用既有 Skill 目录、作用域覆盖、Run 冻结和 use_skill/read_file 加载；只注入目录摘要，正文仍在实际使用后加入。没有自动授予权限或执行脚本。

内置定义为只读，可通过原有 enabled PATCH 禁用，或在用户/项目层同名覆盖。builtin ID 不依赖 Python 安装目录，升级/迁移安装位置不改变身份。仅受信任的随包 builtin 来源允许安装器硬链接；普通用户/项目/Plugin 的共享 inode 限制不放宽，所有来源继续拒绝符号链接/越界。

27 个不同场景通过。新增测试先观察到四项未接入行为失败，再通过实现闭合；三个旧 API 测试改为核对被操作的用户资源，不再假设整个目录为空或首项必为用户 Skill。验证包含权限、覆盖、稳定身份、硬链接、渐进加载及工作流冻结。wheel/sdist 资源核对归 CE06。

## CE05：独立验收与可比较报告

六题诊断集与真实 HTTP 运行器已交付，操作方式、条件控制和局限见[编码评测](coding-evaluation.md)。18 项本地测试通过；五个原始缺陷均失败、已知修复均通过，真实服务配合替身模型的评测链验证成功。用户明确自行执行真实模型评测；当前没有真实成功率或改进幅度结论。

## CE06：集成与交付

本轮工程任务全部完成。一次固定清单回归最终 3,470 通过、8 环境跳过；另新增 5 项边界验证通过。全量 lint、三平台类型检查、最终 wheel 干净安装和源码包独立重建通过。已有测试适配默认 Skill 目录和标准文本块消息，保留安装/权限/恢复的实际行为断言；没有为凑通过率关闭新增能力。完整范围、初始失败与复验、包身份及人工边界见[rc2 交付](../../releases/core-service/rc2.md)。
