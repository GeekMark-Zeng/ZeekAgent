---
status: historical
reviewed: 2026-10-13
---

# SDK 目标机器依赖解析

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/provider-runtime.md) and the documentation index.

[返回索引](../../legacy-documentation-home.md) · [安装与调用](sdk-runtimes.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3b1。新增 `zeekagent provider-runtime resolve`：在实际目标机器的 Python 3.12 环境中，根据已核验版本约束解析完整依赖，生成可审核的 SDKRuntimePlan。现有 validate/install 与不可变 sdk_runtime_ref 保持原有含义。

## 使用流程

```powershell
zeekagent provider-runtime resolve chatdeepseek --output deepseek-host.json --data-dir C:\path\to\service-data
zeekagent provider-runtime validate deepseek-host.json
zeekagent provider-runtime install deepseek-host.json --data-dir C:\path\to\service-data
```

Linux/macOS 使用对应的本机路径。resolve 也接受一份已有 JSON 计划作为版本约束来源；内置 ID 优先取当前平台锁，缺少时取已核验的 Windows 版本集合，**重新在目标机器解析依赖与 wheel 哈希**，不把 Windows wheel 标记为其他平台。只解析当前主机，不提供伪造目标平台的参数。

输出路径必须尚不存在；resolve 不覆盖原计划、不安装 Provider SDK、不创建 Provider 配置或激活环境。输出 JSON 是既有 SDKRuntimePlan，可审核包名、版本、SHA-256、平台后交给 install；成功返回的 sdk_runtime_ref 仅表示内容身份，安装完成并通过原生类导入检查后才就绪。

可使用既有 `--proxy-env`、`--timeout-seconds` 和 `--verbose`；代理从明确选择的环境变量读取，默认不继承其他代理/索引或 Provider 凭据。自动解析当前只支持公共 PyPI；原有手工审核的其他索引计划仍按原安装流程处理。

## 解析和验证规则

临时独立 venv 运行 pip 的公开 `install --dry-run --ignore-installed --report` 接口，限定二进制 wheel，不执行第三方源码构建或把 SDK 装入核心环境。约束文件固定种子计划中的版本：平台相关依赖由 pip 在目标机器判断，种子中的其他平台专属包只作为约束，不强制安装。新增平台依赖会出现在待审核的新计划中。

这是对 pip 报告的有界转换，不实现另一套依赖求解器。报告不是锁文件，服务验证后转换为已有包版本/哈希模型；安装时仍使用 `--require-hashes`。依据见 [pip 安装报告](https://pip.pypa.io/en/stable/reference/installation-report/) 与 [pip install](https://pip.pypa.io/en/stable/cli/pip_install/)。独立集成包遵循 [LangChain 安装方式](https://docs.langchain.com/oss/python/langchain/install)，运行继续使用 [BaseChatModel](https://reference.langchain.com/python/langchain-core/langchain_core/language_models/chat_models/BaseChatModel)；本阶段经 docs-langchain 和 reference-langchain MCP 核对。

- 校验报告版本、实际 OS/架构/CPython 3.12，拒绝不匹配的报告。
- 校验公共 PyPI wheel URL、包名/版本/文件名和 SHA-256，拒绝源码、直接 URL 依赖、撤回包、重复包、缺少根包或改变已固定版本的结果。
- 解析受统一期限、进程输出和报告大小限制；失败/取消等待进程树退出，清理受控临时目录，不留下可执行环境或 manifest。
- 保留现有强制 SDK/底层 SDK 版本限制，不因为重新解析就允许未经支持的 NVIDIA、Apertis 或 Sarvam 版本。
- Windows 子进程显式传入非敏感的架构值；缺少该值会让 Python 的平台标记为空，本阶段已通过失败复现和实际联网流程验证修复。

## 验证与边界

33 项解析/既有 SDK 环境测试通过；联网解析 DeepSeek 得到 39 个包的完整哈希计划，并按该计划实际安装、导入和执行原生 worker，模拟端点返回正文及真实 SDK 解析的用量。新引用为 `sdk_f2981f8f1aa6e9e6060e0a930886923656103fbe3a3b5b79eb87ec9d156f3d10`，只对应本次具体 Windows 计划，不作为未来所有机器的固定引用。

当前宿主未安装 Docker 或 WSL，未取得 macOS/Linux 实机结果。目标机器解析能力已实现，其他操作系统实际安装/执行、更多旧 SDK、在线模型账号仍须独立验收。不能将命令存在或报告成功当作跨平台终验完成。

没有 HTTP 路径、公共 API Schema 或数据库迁移变化；API 仍为 rc.53、151 操作/113 路径/303 Schema。新增 CLI 操作及诊断文本变化见[兼容性记录](../../reference/api/breaking-changes.md)。全服务回归的最终结果另外记入[实施记录](../core-service/implementation.md)，本页不提前标为通过。


## 2026-09-16：安装器修复

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

见[固定安装工具链](installer-toolchain.md)。未运行完整服务套件；剩余 15 项原生接入、最终联合回归和发布验证继续。
