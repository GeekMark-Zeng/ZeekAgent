---
status: historical
reviewed: 2026-10-13
---

# 开发者扩展注册边界

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/context-and-storage.md) and the documentation index.

[返回索引](../../../legacy-documentation-home.md) · [任务清单](../implementation.md)

依据原始蓝图第 14.3 节，V1 提供开发者接口预留。用户安装的配置型 Plugin 与宿主 Python Extension 分开管理；安装 Plugin 不会自动导入 Python 扩展。

`zeekagent.extensions` 提供 `Contribution`、`ExtensionManifest`、`Registrar`、`ExtensionProvider`、`ExtensionRegistry` 和元数据发现函数 `discover`。接口版本为 `1`，Python 包入口组为 `zeekagent.extensions.v1`。入口目标约定为接受 Registrar 的注册函数；发现只读取发行包元数据，不调用 `EntryPoint.load()`，不自动导入目标模块。

保留四类能力：`tool`、`agent_mode`、`command`、`workflow_node`。注册清单包含命名空间、能力名称、说明和输入/输出 Schema；完整名称为 `extension:<namespace>/<kind>/<name>`，与内置和 Plugin 名称分开。同命名空间不能覆盖，同清单中的重复能力整体拒绝，不保留半份注册结果。注册时冻结描述，读回副本，调用方不能通过修改字典变更已经注册的内容。

V1 注册表是声明接口，不激活运行时工具、HTTP 命令、Agent 模式或自定义工作流节点，也不提供扩展安装和执行 API。运行时加载、实现工厂、兼容性协商和逐能力接入留待扩展执行机制启用时实现。工作流仍只接受五类 V1 节点；客户端 UI 扩展属于客户端项目。

开发包可声明以下入口；V1 服务启动不会加载它：

```toml
[project.entry-points."zeekagent.extensions.v1"]
example = "example_extension:register"
```

```python
from zeekagent.extensions import Contribution, ExtensionManifest, Registrar

def register(registrar: Registrar) -> None:
    registrar.register(ExtensionManifest(
        namespace="example",
        contributions=[Contribution(
            kind="command",
            name="explain",
            description="Describe a project component.",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )],
    ))
```

验证覆盖四类注册、命名空间冲突、原子拒绝、可变数据隔离、无导入发现和接口版本拒绝。没有将声明登记误报为自定义能力已经可执行。
