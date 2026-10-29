---
status: expired
reviewed: 2026-10-18
---

# UltraBuild 架构协作与模块验证流水线

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

UltraBuild 可以在模块形成固定交付后立即启动独立验证，同时继续其他已就绪的开发。按实际风险选择单模块、关联模块组和整体用户路径的检查；局部通过不替代缺失的集成检查，不强制固定的三级组合。设计与取舍保留在[已批准讨论记录](../../design/discussions/ultrabuild-module-verification.md)，普通执行流程见[Agent 执行与协作](agent-execution.md)。

复用原生 Agent 图、持久队列和固定快照。当前通用任务、私有候选与受控集成见[实现说明](generic-work-agents.md)。不再使用 record_collaboration_route，不强制固定子角色或完整架构阶段。

主 Agent 补跑受阻验证命令后，报告任务的身份包含 `execution_round`，确保在相同文件快照上也能重新评估新增命令证据，而不是返回补跑前的阻塞报告。新报告复用已完成命令的真实回执，不重新执行命令；修改命令、改变输入范围、未知结果和权限撤回仍按原规则拦截。相关完整回归见[默认 current-7 全量验收](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

项目测试从第一次执行起优先用 `run_validation` 声明准确依赖，不先用 `run_shell` 测完再为换取固定快照回执执行同一检查。已有合格 shell 回执仍可由原资格规则提供给验证者，不强制“转换”。这是执行指导，不是命令结果缓存，也不允许隐式省略新请求。真实对照中复验从 13 次工具调用降至 7 次，仍读取实际受影响的调用者和 harness；结果与限制见[同等复杂度小游戏对照](../../verification/core-service/ultrabuild-comparison-2026-10-18.md)。

## 设计与准入

普通独立任务不必先注册完整模块计划；需要模块交错验证时，主 Agent 可直接配置最小合同，边界不明确时先委派有界分析。已有交付、原负责人及检查点保持不变。设计须区分以下关系，不能把运行时调用直接转为开发串行依赖：

| 关系 | 必须说明的内容 | 执行用途 |
|---|---|---|
| 开发依赖 | 前置交付、接受条件、版本、可并行组合、必需串行顺序及原因 | 决定哪些工作可以开始 |
| 运行时调用与数据关系 | 调用方、被调用方、接口、数据流、共享状态及必要时序 | 确定联调范围及变更影响 |
| 验证依赖 | 必需模块版本、测试、配置和环境，模块／组／整体的覆盖范围 | 决定检查触发、复用与失效 |

存在运行时调用不等于开发必须串行；双方可以依据已接受的稳定接口独立实现。依赖实际生成产物或未定契约的工作必须等待。任务依赖必须无环，不能把运行时回调直接翻译为互相等待的开发任务。

分析任务只给出建议。主 Agent 审定后调用 `configure_module_pipeline` 注册合同，服务校验精确路径、固定负责人、依赖无环及引用完整性。声明的运行时关系需要关联组或整体验证；检查可以逐步补充，未覆盖模块、需求及关系记录为 pending_coverage，最终完成前须补齐。一个必要检查可以覆盖多个模块及需求；覆盖已充分时，无须再机械增加同范围的局部、组和整体检查。

## 配置参数与有效示例

`configure_module_pipeline` 的参数是 `plan` 和可选的 `expected_revision`。首次注册省略版本；修订前通过 `get_module_pipeline` 读取当前版本。修订仍保留原负责人、文件归属和已要求的验收条件。

| 字段 | 填写规则 |
|---|---|
| `modules[].owner_key` | 固定负责人标识；主 Agent 使用 `main`。子任务以相同 `start_agent_task.owner_key` 绑定，修复仍交给原负责人。 |
| `modules[].files` | 明确的工作区相对文件，使用 `/`。包括本模块要创建的测试文件；不得使用根目录、目录模式、绝对路径、父目录跳转或 `.git`，不同负责人不能重叠。 |
| `modules[].depends_on` | 仅声明必须先取得已接受实际产物的模块，并在 `dependency_notes` 说明释放条件。稳定接口或运行时调用关系本身不强制串行。 |
| `scopes[].module_ids` | 局部检查选一个模块；组检查至少两个；整体检查选全部模块。服务自动纳入这些模块的文件和必需的已接受输入。覆盖可在必要的组或整体检查中一并完成，不要求每个模块再设置独立局部检查。 |
| `scopes[].input_paths` | 额外需要的明确文件。只检查模块文件时省略或使用 `[]`；它不表示“零输入”。额外配置／测试文件从获准的固定视图捕获；其他模块的实际文件必须来自相应交付，局部输入可能引入串行前置关系。 |
| `scopes[].requirement_ids` | 显式引用 `requirements` 的键；每项需求至少由一个启用且必需的检查覆盖，仅在自然语言指令中提到需求不算关联。 |
| `scopes[].relationship_ids` | 显式引用 `relationships[].id`；每项关系至少由一个启用且必需的组／整体检查覆盖，且包含关系两端模块。 |

**两个同名字段的范围不同：** `run_shell.input_paths` 可以使用 `.` 表示完整命令输入；`configure_module_pipeline` 的 `scopes[].input_paths` 只接受明确文件，拒绝 `.`。整体检查用 `level: "overall"`、全部 `module_ids` 及 `input_paths: []` 表达，不展开整个工作区，也不扩大读取或写入权限。组或整体检查可以同时覆盖其中模块及声明的调用关系；是否另设局部检查取决于缺陷定位和实际风险，无须重复证明同一验收项。

下面是与模型实际可见的工具说明同步、经过实际参数校验的最小双模块调用示例。统一注册层确保示例在 LangChain 绑定后仍然保留，机制见[工具参数与反馈](../../../implementation/core-service/tool-contracts.md)。共享接口已经确定，因此开发可以并行；整体检查等待真实交付。`check.enabled` 和 `check.required` 省略时均为 `true`。示例只说明配置格式，不会自动安装到用户任务，也不要求简单任务强行拆成两个模块。可执行代码仍遵守项目级必需检查与真实进程证据要求。

```json
{
  "plan": {
    "design_summary": "Two independent files share an agreed state interface; no extra framework.",
    "requirements": {
      "display": "The view displays the state produced by the logic."
    },
    "modules": [
      {
        "id": "logic",
        "owner_key": "logic_owner",
        "objective": "Produce the next state.",
        "files": [
          "src/logic.js"
        ],
        "acceptance_criteria": [
          "nextState() returns the expected state without mutating input."
        ],
        "interface_contract": "nextState(state, action) returns {score: number}.",
        "parallel_notes": "Implement independently against the agreed state interface."
      },
      {
        "id": "view",
        "owner_key": "view_owner",
        "objective": "Display the supplied state.",
        "files": [
          "src/view.js"
        ],
        "acceptance_criteria": [
          "render(state) displays state.score without changing state."
        ],
        "interface_contract": "render({score: number}) displays the score.",
        "parallel_notes": "Use a fixed state fixture; the logic implementation is not a prerequisite."
      }
    ],
    "relationships": [
      {
        "id": "state_view",
        "source": "logic",
        "target": "view",
        "kind": "data",
        "contract": "The state returned by nextState() is passed to render()."
      }
    ],
    "scopes": [
      {
        "id": "logic_local",
        "level": "module",
        "module_ids": [
          "logic"
        ],
        "check": {
          "name": "logic_local",
          "executor": "worker",
          "stage": "test",
          "requires_process": true,
          "instructions": "Use run_validation to check nextState() outputs and input immutability."
        }
      },
      {
        "id": "view_local",
        "level": "module",
        "module_ids": [
          "view"
        ],
        "check": {
          "name": "view_local",
          "executor": "worker",
          "stage": "test",
          "requires_process": true,
          "instructions": "Use run_validation to check render() with a fixed {score: 7} fixture."
        }
      },
      {
        "id": "integration",
        "level": "overall",
        "module_ids": [
          "logic",
          "view"
        ],
        "requirement_ids": [
          "display"
        ],
        "relationship_ids": [
          "state_view"
        ],
        "input_paths": [],
        "check": {
          "name": "integration",
          "executor": "worker",
          "stage": "test",
          "requires_process": true,
          "instructions": "Use run_validation with both accepted modules; pass real nextState() output to render() and assert the displayed score."
        }
      }
    ]
  }
}
```

路径校验反馈精确到数组下标，例如 `plan.scopes.4.input_paths.0`，说明 `.` 的替代写法。通过字段格式校验后，将尚未覆盖的局部模块、需求和关系列为 pending_coverage；允许逐步补齐，最终完成前必须覆盖全部必需项。未知引用也指出所在范围与字段。反馈有长度和条数上限，不回显整份计划正文；超出时提示仍有额外错误。

无效输入作为 `status: error` 的工具结果返回模型，模型应修正计划并重新调用；不将路径自动扩大为工作区，不猜测需求覆盖，不把失败当成成功，也不进入配置持久化或子任务派发。实际准入仍执行原来的当前版本、固定负责人、权限、依赖和快照检查。

服务不能仅凭一份关系图证明代码没有遗漏的依赖。通用分析任务和独立验证任务检查实际实现；输入或关系不明确时，受影响的并行和证据复用不能按“无依赖”处理。

设计优先复用已有结构，新增模块、抽象和依赖须解决当前问题。不为占满 Agent 名额强行拆分，也不为假设中的功能预建通用框架。边界、依赖、归属和验收明确后结束前置设计，内部算法交给实际实现者。

## 工具与持久身份

| 模型工具 | 用途和边界 |
|---|---|
| `configure_module_pipeline(plan, expected_revision)` | UltraBuild 主 Agent 注册或修订合同；已有合同修订需要当前版本，并保留原模块、归属和验收要求 |
| `start_agent_task(..., owner_key)` | 将计划中的负责人绑定到原 `task_id`，可写文件必须恰好等于该负责人负责的模块文件集合 |
| `publish_module_delivery(module_id, summary)` | 主 Agent 或原实现任务发布自己负责模块的固定版本；不接受整个子任务，不转移文件归属 |
| `get_module_pipeline(retry_check_ids)` | 获取有界进度、检查和阻塞；可显式请求符合恢复条件的只读检查重试 |
| `accept_module_delivery(module_id, version)` | 主 Agent 审阅证据后接受指定版本；服务仍核对当前输入和必需局部检查 |
| `repair_module_deliveries(module_ids, feedback)` | 为具体失败登记共享预算内的一批修复，返回原负责人；准入前重新检查实时写权限和任务范围 |

这些是模型工具，不是新增 HTTP 操作。开发目标的 `Development.module_pipeline` 保存计划、修订、负责人映射、交付版本、检查、发布回执和修复批次。`AgentTask.contract.owner_key` 是合同负责人标识；`AgentTask.module_inputs` 记录该执行实际绑定的上游版本。

模块依赖写在计划中，不能同时给同一模块负责人填写普通子任务的 `depends_on`，避免把阶段性交付错误地变成整个负责人任务的串行屏障。`owner_key="main"` 表示主 Agent 文件；其余负责人绑定一次后保留整个 `development_id` 内的原 `task_id`。同一负责人可以负责多个模块并顺序写入，其他 Agent 对其固定交付的验证可以同时进行。

发布回执和修复请求具有稳定身份；重复请求返回已有记录，不新建交付或重复扣减批次。修订检查、执行代次和既有文件租约继续拒绝过期操作。发布、接受等元数据动作不授予工作区写权限；正式代码和测试文件仍由原负责人生成变更；子任务变更只写入私有目录，主 Agent 接受后由运行时受控应用到正式项目。

## 开发与检查交错执行

```mermaid
flowchart TD
    A[主 Agent 按需委派有界分析] --> B[确定最小合同与必要覆盖]
    B --> C[注册计划，绑定原负责人]
    C --> D[按依赖和共享容量开发]
    D --> E[发布模块固定版本]
    E -.->|不冲突的就绪工作继续| D
    E --> F[服务派发只读局部检查]
    F --> G{必需局部检查通过}
    G -->|是| H[主 Agent 接受指定版本]
    H --> I[就绪关联组检查真实调用与数据协作]
    I -.->|无关开发继续| D
    I --> J{全部交付与必要组级检查就绪}
    J -->|是| K[收束写入，验证稳定整合版本]
    K --> L{最终门禁通过}
    L -->|是| M[完成开发目标]
    G -->|否| N[区分缺陷、缺证、环境与未知结果]
    I -->|失败| N
    L -->|否| N
    N -->|有预算的代码修复| O[固定一批问题，原负责人修复]
    O --> E
    N -->|环境或中断| P[核对原执行，符合条件后有限重试]
    N -->|预算耗尽或无进展| Q[保留进度和阻塞，等待必要决策]
```

服务在收到交付后创建 `managed_by="verification"` 的只读持久任务，完成后验证并归并报告。主 Agent 不需要对每次内部状态变化重新规划；交付接受、合同变化和失败处理仍需要明确决策。已安排的检查不会因为再次读取状态而重复派发。

验证者收到需求正文、相关模块的目标和验收准则、接口与调用契约，以及实际版本和可复用回执；不会只收到无法解释的需求 ID。静态检查上下文在计划准入时限制为 24,576 字符，执行上下文上限为 32,768 字符；超限明确要求缩小合同，不截断验收义务。

分析、实现及验证任务共用 `limits.subagents_per_run`；按依赖及防饥饿排序，不按固定角色无条件优先。等待容量的任务留在持久队列，不创建只占等待资源的 worker。

## 覆盖层级与固定输入

| 层级 | 开始条件 | 结论范围 |
|---|---|---|
| 模块 | 已发布交付及必需输入可固定 | 当前模块版本的局部行为 |
| 关联模块组 | 组内要求的模块版本已接受 | 指定版本组合的真实接口、数据和状态协作 |
| 整体 | 全部交付和必要组级检查就绪，写入者收束 | 稳定整合版本及用户关键路径 |

这三个层级描述检查范围，并非每次都必须执行三轮。只有启用且必需的检查计入完成覆盖；缺失项保留在 `pending_coverage`，正式完成时仍会拦截。

局部与组级检查使用从基线、原负责人文件和已接受交付组合出的封闭输入快照。路径采用精确相对文件；缺少输入、路径别名冲突、越出快照范围或不一致的版本组合会受阻。不能从兄弟任务正在变化的工作区补读输入，也不能用模拟输入声称真实集成通过。

实际输入按显式开发依赖和局部检查引用的文件负责人递归解析，不能只记录直接上游。局部输入引用另一个模块的文件时，该模块也成为实际前置项；隐藏在这类引用中的循环同样拒绝。关联组声明的组外模块输入必须来自已接受版本，版本一并进入检查身份。非模块配置从成员交付冻结的内容组合，成员捕获版本不一致时受阻，不退回初始基线或临时读取当前工作区。

报告关联检查合同、模块版本、实际快照、捕获配置、执行身份和真实回执。`requires_process` 要求合法成功进程；退出码为零仍需独立判断验收覆盖。必需检查不能通过模型自报 skipped 解除。

修复和后续编辑使相关模块、依赖模块及使用其输入的检查失效；无关固定输入的证据可保留。进程回执还核对执行环境指纹。只在服务实际限定的输入范围内实现局部复用，不能凭模型提供的依赖文件列表缩小任意命令的影响范围；全项目和输入范围不明的命令仍使用完整稳定整合输入。

最终门禁重新核对当前文件、依赖版本、必要检查和环境，不能把单模块通过拼成缺失的组级或整体结论。已注册流水线完成时，主图复用其真实报告进入最终答复，避免再启动一套相同的末尾全面验证。没有注册流水线的任务继续使用既有验证流程。

项目配置和自动生成的必需检查，必须由覆盖全部模块的关联组或整体检查承担；单模块 Tester 不能抵消项目测试义务。纯文档任务仍可以只做相应审阅。

隔离命令写回也是新的文件修改边界。服务重新核对实际变化文件、原负责人及当前依赖，并比较命令输入快照与已接受依赖的实际内容；依赖过期或已更新到不同内容时拒绝回写。已保存的成功或拒绝回执先行返回，不为恢复状态重跑命令。

## 有界修复与安全继续

### 补交付与增量命令证据

受阻报告的 `findings` 只列出具体可修复的源码或断言缺口，并标明受影响文件。纯环境缺失、权限拒绝、正面结论和可选建议放在摘要；没有具体源码修复项时，不自动消耗修复批次重新编辑文件。既有准确命令协调和策略恢复仍独立处理；未满足的必需检查保留 blocked，并将具体原因交给人工决策，不改为 passed 或 skipped。

末轮模型执行期间到达的用户引导，也会在任务边界、验证前和最终收尾前核对。发现待应用输入时进入已有 SteeringBoundary，由原有 generation／检查点流程处理，不能先派发一个必然因 pending scope 受阻的验证任务，再依靠源码修复偶然恢复。

同一任务在同一 Invocation 内只补报告或模块交付时，不再仅因执行代次递增就拒绝旧自测回执。服务保留原 Operation 和 Process，不重写原代次、不重新执行命令；重新核对已知成功结果、任务及 Run／generation／Invocation、原始基线、工作副本、捕获策略、当前执行环境和候选内容。通过后在当前交付附加来源代次和本次核对代次。换负责人、换 Invocation、输入变化、策略变化或结果未知，不能沿用此规则。

`run_validation.input_paths` 全部为存在的精确文件时，命令实际只能看到这些文件及其父目录；必须同时声明导入源码、配置、测试和 fixture。声明目录、`.` 或没有明确范围时，继续使用完整固定输入。遗漏依赖会产生真实的缺失输入错误，不能偷偷从主工作区补读。复用比较实际运行时的完整可见输入，不单凭模型报告的依赖列表缩小范围。

普通末尾验证也能向后续检查提供已安全结束的流水线验证者回执。原有主 Agent 与已接受实现者的证据仍受各自身份规则约束。检查者需要独立判断命令是否覆盖当前验收；提供回执不等于自动通过。无关文件变化可以保留封闭输入检查，相关源码、配置、依赖、环境或捕获策略变化会使其失效。读取／搜索范围不明确的报告仍保守处理，正式完成前再次核对回执和环境。

同一 Run／generation 的主执行在引导后续接新 Invocation 时，当前持久身份必须仍为顶层主 Agent，才可核对更早的顶层主执行回执；不跨代次或借用未来执行、子 Agent 的身份。提示词候选数量／文本上限只影响提供哪些候选，报告返回后的资格复查按已经提供且实际引用的 ID 精确读取，避免并行新证据将有效旧 ID 挤出列表。该规则不改变任务归属、恢复点或原 Operation，也不重复执行命令。

最终验收除进程回执外，还可收到同一 Run／generation 内已安全接受的只读验证范围、验收条件与完整报告。仅当任务／Invocation／执行 epoch、工作区内的完整原基线摘要和所有已提供回执均匹配时提供；输入变化、未接受任务、外部进程或旧代次不提供旧判断。交接内容有字符包络，完整报告放不下则回退原有证据流程，不截断 findings 或隐藏限制。它们是供复核的引用数据，不能授权、增加要求或自动通过最终检查；验收仍负责未覆盖行为、真实关联与具体疑点，再次核对结果。这样避免有了已接受的覆盖判断后，仍从头重读整套未变测试。

完整报告放入既有冻结上下文的 `retained_verification_reports` 字段，使用该合同字段的实际剩余字符空间，不再另设 8,192 字符的子额度。既有审查 delta、预览／产物来源与快照身份保留。已准入验证任务恢复时直接使用原冻结上下文，不重新组装为新合同。实际历史报告和较长报告回归用于核对交接确实适用，而不只验证短样例。

验证任务必须针对实际入口与用户要求的行为。复制实现逻辑的测试不能证明入口正确；缺少必要浏览器行为证据仍然受阻。能够执行真实入口的忠实测试可证明其覆盖的行为，但不能外推浏览器布局、渲染或输入行为。不得仅因偏好的工具、框架或 HTTP 服务不可用，就在每轮复验增加新的必需条件。后续审查保留未受影响的有效结论，只检查修复差异、原问题和真实受影响依赖。

`pipeline.verification.max_repairs` 仍为 0–3，默认 3；流水线按整个开发目标的修复批次共享，多个模块不分别获得新额度。一批在准入时固定失败检查和目标版本；重复请求复用已有批次，换 Run、Invocation 或模式不重置预算。达到上限仍保留未通过状态，不能削弱验收要求来结束。

组级或整体失败后的修复派发，会在同一事务中重新打开目标交付并使受影响证据失效，让原负责人具备可调度工作。未受影响模块保留验收状态；不能出现负责人已排队、却因为所有模块仍是已验收而永远无法启动的情况。

同一模块／检查的 finding 集合连续两批修复后仍未改善时，在第三批前提前停止并要求重新判断方案。匹配依据检查身份、模块及去重和空白归一化后的 finding 内容，不因换快照或 worker 获得新机会；它不是任意自然语言语义等价判断。只有新版本或新证据能够支持真实复查，不能通过无意义修改或更换表述宣称问题已解决。

环境故障、缺少证据和报告格式问题不自动等同于代码缺陷。`get_module_pipeline(retry_check_ids=[...])` 只接受经过核对的受阻只读检查：原 worker、Invocation、进程和效果必须已安全结束，环境／权限／配置有相关变化，或者已确认属于安全中断。相同恢复条件不反复执行；一个检查范围累计尝试达到四次后，不再追加恢复尝试。发布新交付仍会按新输入触发必要验证，但不会重置代码修复预算。结果未知先核对，不能据此自动重跑命令。

已完成的只读验证进程可以保留为恢复候选，不要求再次执行同一命令。恢复报告引用 `retained_process_ids` 时，服务重新核对原任务、Invocation、代次、租约收束、真实成功结果、固定快照、捕获配置和当前环境；任何未知效果或不匹配都拒绝复用。通过核对的旧回执与新执行证据共同接受覆盖判断，不把旧 worker 的执行权带回当前运行。

原检查因结果未知而受阻后，如果核对产生了可信的终态，服务按新的任务修订重新收集已有报告和回执。`observed_task_revision` 记录已经处理的修订，避免重复读取不变结果；能由原完成证据解决的检查不重新发起模型或命令。

UltraBuild 安全切换为 Build 后，已有计划、交付和预算保留。Build 可启动及继续只读通用任务，但不开放新的私有实现或计划配置，也不恢复可写工作任务。修复须遵守既有主 Agent 接管规则；切回 UltraBuild 后仍沿用原负责人。关闭、暂停和交接同时关闭开发与验证的新派发。

操作回执能够避免已识别请求被重复提交，但外部命令和服务存在结果未知的情况，因此不承诺外部效果普遍“恰好执行一次”。历史、检查点和文件版本用于核对事实，不自动回滚真实工作区或重放已完成操作。

## 无进展收敛与最终答复

最终验证发现代码问题后，自动修复仍受既有批次上限约束；如果一次修复后输入快照、环境、失败 findings 与所引回执都未改变，不再耗尽剩余轮次执行相同修复。原失败报告保持失败，并明确返回“修复后没有新输入或证据”的原因。真实文件变化、新 findings 或新回执仍可触发有界复查；不以耗时或 Token 数量判断结束，也不把停滞当作通过。

最终答复阶段使用只读的消息投影：保留全部用户消息、持久摘要、实现交付说明和服务验证结论，去除旧工具调用与原始探索输出。投影在上下文压缩前应用，仅影响最终答复请求；完整历史和原图检查点不变，回复阶段不开放执行工具。必要证据缺失仍等待原有明确决策，不自动豁免质量门禁或结果未知核对。

### 复验的旧源观察与有界输出

末尾检查和模块检查的新合同现在包含增量／完整分配范围的复验计划。要求、捕获策略不变时，可以收到 `unchanged_prior_sources`：仅来自上次同会话 Invocation 的成功完整单页读取，且前后文件身份及实际回执摘要相符。部分读取、未读文件和变化输入不提供为完整旧观察。它只支持保留未受影响的旧判断，不自动通过本轮检查；原 findings、新差异和必要依赖仍须验证。要求或捕获策略变化时明确要求新的完整分配范围覆盖。

大 delta 转产物时，在字符包络内保留文件身份清单及完整原报告，避免仅有数量而重新发现路径；正文省略保持显式，不凭预览推定源代码已检查。已准入合同的恢复继续使用原合同，不原地换新提示词。

验证请求在原生压缩之后可将完全相同的成功源页合并为指向同请求完整副本的引用；只有净节省时生效，不持久化引用、不修改原工具历史，也不缓存新工具调用的授权。不同页、版本、失败、预览或歧义调用 ID 均不合并，必要分页继续正常执行。通用工作 Agent 按验证 purpose 使用精简指导，保留全部门禁、报告 findings 和依赖义务。

提供给验证者的命令输出预览保持有界首尾，明确标记中间省略，保留完整 stdout／stderr 产物入口。不能根据退出码或可见汇总自动通过，必要细节位于省略区时仍应读取。原回执资格与效果恢复校验不变。实现及测量边界见[复验输入与模型耗时分析](../../verification/core-service/ultrabuild-review-latency-2026-10-18.md)。

## 已验证范围与限制

受控模型输出驱动的真实 LangGraph 图已验证：A 的独立审查开始后，同一原负责人继续写入 B；随后完成局部、关联组和整体验收。另已验证 UltraBuild→Build 安全交接后继续固定输入检查和最终完成，Build 不开放可写子任务入口。这些测试经过实际持久任务、工具分派、文件快照和报告校验，不只是提示词断言。

测试使用确定性模型替身，尚未量化真实 Provider 下的端到端耗时、Token 用量和质量收益，不报告固定提速百分比。任意程序依赖自动推断、完整写时复制快照、Provider RPM/TPM 调度及 microVM 不在当前实现内。

前端继续使用既有轨迹和 Agent 视图展示工具与验证专家；没有新增独立模块甘特图或流水线配置页面。架构关系仍依赖对真实代码的分析和审查，服务只强制验证可机器判断的合同、权限、版本及证据条件。

流水线实施记录见[2026-10-16 验收](../../verification/core-service/module-verification-2026-10-16.md)；参数说明、有效示例和错误反馈的补充验证见[2026-10-17 修复验收](../../verification/core-service/module-configuration-2026-10-17.md)。

| 源码或测试 | 内容 |
|---|---|
| [module_pipeline.py](../../../../CoreService/src/domain/module_pipeline.py) | 计划、并行串行依赖、运行时关系与三级覆盖合同 |
| [module_pipeline_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline_tools.py) | 模型可见参数、完整示例和有界校验反馈 |
| [配置反馈测试](../../../../CoreService/tests/runtime/test_module_pipeline_feedback.py) | 文档／Schema 示例一致性，无效入参不产生配置或文件副作用 |
| [module_pipeline_state.py](../../../../CoreService/src/domain/module_pipeline_state.py) | 持久交付、检查和修复状态 |
| [runtime/module_pipeline.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline.py) | 发布、验收、检查调度、修复和完成门禁 |
| [module_pipeline_guard.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline_guard.py) | 原负责人、依赖准入、写入与证据失效 |
| [module_scope_inputs.py](../../../../CoreService/src/modules/execution/internal/runtime/module_scope_inputs.py) | 递归前置项、局部与关联组的真实版本输入 |
| [module_pipeline_policies.py](../../../../CoreService/src/modules/agent/internal/runtime/module_pipeline_policies.py) | 合同修订、有界摘要与无进展停止 |
| [module_snapshots.py](../../../../CoreService/src/modules/agent/internal/runtime/module_snapshots.py) | 封闭模块输入和版本组合 |
| [module_check_recovery.py](../../../../CoreService/src/modules/agent/internal/runtime/module_check_recovery.py) | 有界检查恢复与未知效果核对 |
| [图执行测试](../../../../CoreService/tests/runtime/test_module_pipeline_graph.py) | 交错开发、固定检查及三级验收 |
| 安全切换测试（旧引用 `../../../CoreService/tests/runtime/test_module_pipeline_handoff.py`，本次已移除） | Build 延续只读验证 |
