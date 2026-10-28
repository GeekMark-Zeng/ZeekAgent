---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# CoreService 0.1.0rc2 编码能力增强候选

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


[文档索引](../../../legacy-documentation-home.md) · [增强设计](../../core-service/features/coding-context.md) · [编码评测](../../core-service/features/coding-evaluation.md) · [历史 rc1](README.md)

本版新增版本化的七角色开发规范、有权限和预算限制的项目/执行环境简报、五个渐进加载的内置开发 Skill、真实模型输入的 token 分项诊断，以及六题独立编码评测工具。详细能力与限制见设计和评测文档。

不追求固定填入 20–30k token。普通问候保持轻量，项目简报最多 768 估算 token，Skill 正文按需加载。行为规范、项目事实、工具定义和实际 Provider 用量分开观察；没有把模型调用估算值当真实账单。

## 兼容性

- 公共 HTTP API 保持 151 操作 / 113 路径 / 313 设计 Schema，设计契约仍为 `1.0.0-rc.67`；新增诊断使用既有开放对象，不增加客户端必填字段。
- 新安装的 Skill 目录包含五个 builtin 资源；可禁用或在用户/项目层覆盖，定义不可原地重写。客户端应按 ID/名称访问，不假定空列表或固定首项。
- 新 Run 使用内部执行版本 34。旧 Run 继续使用冻结的角色/Skill 与既有执行语义。旧程序不识别新 Run 版本，降级须使用升级前备份，见[兼容性记录](../../../reference/api/breaking-changes.md)。
- 没有新增数据库迁移或依赖包。模型、权限、MCP 与 Provider 的已有配置继续有效；没有引入 Deep Agents。

## 安装和交付

候选材料位于 `CoreService/dist/0.1.0rc2/`。与 rc1 分开存放；旧候选及其哈希不被覆盖。安装使用同目录依赖约束：

```powershell
uv venv --python 3.12
uv pip install -c requirements.lock.txt ./zeekagent_core-0.1.0rc2-py3-none-any.whl
uv pip check
./.venv/Scripts/python.exe -m zeekagent.evaluation list
```

上述为 Windows 命令，macOS/Linux 将解释器路径改为 `.venv/bin/python`。启动和配置方式沿用[服务 README](../../../../guides/core-service.md)。真实编码评测由用户执行，命令与对照条件见[评测手册](../../core-service/features/coding-evaluation.md)。评测运行器通过现有 API 调用模型，并执行本机测试代码，不是 OS 沙箱；建议使用专门测试环境。

## 验证与待验收

固定清单 3,478 个场景分 35 个进程组执行一次：最终 3,470 通过、8 环境跳过；另新增 5 项边界测试通过，合计 3,475 个不同场景通过。8 项跳过为 4 个真实 Docker 场景和 4 个需要符号链接权限的场景。

最初 14 项失败全部保留记录并定向复验通过：6 项旧安装测试假设 Skill 目录为空，5 项替身/断言依赖旧提示词或单字符串消息，3 项缺少测试环境的 Docker SDK。已改为核对资源增量和标准消息内容，恢复锁定的可选依赖；没有关闭内置 Skill、降低权限或删除断言来消除失败。测试开发环境应使用 `uv sync --locked --all-extras`；这不要求普通服务安装总是启用 sandbox。

本轮 Provider 回归复用已按锁安装的 69 个 Windows SDK 测试环境，通过 `ZEEK_TEST_SDK_DATA` 指定目录。它们不打进核心 wheel；供应商响应由测试端点提供，不能替代真实账号验收。

5 项新增边界验证先复现再修复：无效成功标记/空报告（3 项）、工作副本缺文件时禁止派发（1 项）、读取前拒绝特殊文件（1 项，文件类型故障注入）。改变这些行为后还定向复核了正常评测和已知修复。

全量 ruff、543 个源文件的 Windows/Linux/macOS 类型检查通过；后续受影响模块已复核。Windows 新环境实际安装最终 wheel，核对 151 个 API、七角色规范、五项内置 Skill、评测 CLI 与独立验收子进程，依赖检查通过。uv 硬链接安装的五个 Skill 均正常发现（链接数为 2）。

源码包在独立目录重建 wheel，649 个归档条目内容全部一致；最终安装环境中 644 个包内条目与分发 wheel 逐字节一致。依赖约束与 rc1 相同。分发目录的 `release-manifest.json` 记录源码提交和文件摘要，`SHA256SUMS` 可验证归档；`regression-evidence.json` 保留逐场景结果及复验记录，`installed-evidence.json` 与 `package-comparison.json` 记录包检查。没有覆盖 rc1 文件。

真实模型质量评测由用户明确自行执行；其他真实设备、账号、Docker、钥匙环、Apple 和 Sidecar 验收仍沿用[人工验收手册](../../../verification/core-service/user-acceptance.md)，不沿用替身结果填“通过”。当前没有真实任务成功率提升结论，没有推送 Git、发布 PyPI 或部署生产。
