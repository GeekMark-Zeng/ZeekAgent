# HyperAgent 演示文案与示例任务

此文档提供独立交互演示使用的中文文案。工作区、回执、时间和审批都是虚构的示例；不会触达本机项目或服务商。

```json
{
  "studio": "ZeekAgent Studio", "prototype": "交互演示", "global": "全局协调", "channel": "协调对话",
  "releaseTitle": "支付链路联合验收", "untitled": "新的协调目标", "objective": "当前目标", "objectives": "切换协调目标",
  "newGoal": "新建目标", "history": "目标记录", "current": "当前", "more": "目标操作", "statusTitle": "工作区状态",
  "statusSwitch": "查看工作区状态", "close": "关闭", "back": "返回状态", "you": "你", "today": "今天",
  "releaseRequest": "请协调各工作区完成支付链路的联合验收，重点确认退款回调和账单是否一致。",
  "releasePlan": "已为 10 个工作区登记工单，先派发接口和支付主流程。等网关与支付服务交付结果后，联调工作区会用这两个版本一起验证。",
  "planTitle": "本次分工", "planWidth": "10 个工作区", "planFirst": "接口与支付主流程", "planFirstHint": "网关、支付、订单等 5 项先行",
  "planSecond": "核对与联合验收", "planSecondHint": "审计、客户端及联调工作区跟进", "openDistribution": "查看全部工单",
  "attentionNote": "billing-audit 需要读取一份脱敏账单样本，才能比对退款金额。其他工作区会继续执行。",
  "reviewAction": "查看审批", "reviewed": "审批已处理", "agentName": "HyperAgent", "userLabel": "用户",
  "composerPlaceholder": "给 HyperAgent 追加要求…", "composerNew": "描述这个工作区需要完成的目标…",
  "target": "接收对象", "whole": "整个目标", "selectWorkspace": "选择工作区", "send": "发送指令", "enter": "Enter 发送", "shiftEnter": "Shift + Enter 换行",
  "emptyGoal": "从一个协调目标开始", "emptyNote": "选择承接的工作区，然后告诉 HyperAgent 要交付什么。",
  "emptyTasks": "尚未派工", "emptyTasksNote": "发送目标后，可在这里查看工作区收到的指令和执行状态。",
  "noTarget": "请先选择承接本次任务的工作区。", "tasks": "工单", "activity": "最近动态", "capacity": "全局执行名额",
  "coordinating": "协调中", "needsDecision": "需要处理", "waiting": "等待派工", "approvedQueue": "已获批，待名额",
  "capacityHint": "所有目标共用的执行名额", "workspaceCount": "个工作区", "completedCount": "项已完成",
  "filterLabel": "筛选工单", "all": "全部状态", "approval": "待审批", "running": "执行中", "queued": "待名额", "dependency": "待依赖", "done": "已完成", "blocked": "受阻",
  "attentionGroup": "需要你处理", "workGroup": "正在执行", "waitGroup": "等待派工", "doneGroup": "已完成",
  "nothing": "没有符合条件的工单", "nothingNote": "切换筛选可以查看其他工作区。", "clearFilter": "显示全部",
  "listOf": "个工单", "detail": "指令详情", "receipt": "指令回执", "received": "工作区已接收", "notDispatched": "已登记，尚未派发", "from": "来自 HyperAgent",
  "latestInstruction": "最近指令", "originalInstruction": "分派指令", "dependencies": "前置交付", "rawSession": "查看模拟会话", "sessionPreview": "工作区会话预览",
  "sessionNote": "这是该工作区的模拟执行记录。", "draft": "补充指令", "receiptAt": "已接收", "delivered": "已交付", "inQueue": "等待执行名额", "waitForInputs": "等待前置版本", "runningLabel": "正在处理",
  "sample": "billing-sample.json", "reviewTitle": "读取脱敏账单样本", "reviewScope": "仅本次读取", "reviewText": "billing-audit 请求读取模拟账单样本，以核对退款回调与入账金额。",
  "reviewWarning": "此操作只改变 Demo 状态，不授予任何真实权限。", "allow": "批准一次", "deny": "拒绝", "approvalAllowed": "已批准一次", "approvalDenied": "已拒绝样本读取",
  "allowedNote": "已批准本次读取。billing-audit 会在轮到它且有空闲名额时继续。", "deniedNote": "读取请求已拒绝，此项保留为受阻，其他工作区不受影响。",
  "queueDetail": "轮到这项工单且工作区有可用名额时开始。", "dependencyDetail": "待 api-gateway 和 payment-core 交付当前版本，再开始联调。",
  "waitingDetail": "本项等待你的决定，当前不占用执行名额。", "blockedDetail": "样本读取未获批准，这项工作尚未通过验收。",
  "completedDetail": "工作区提交了模拟验收回执。", "activeDetail": "工作区已确认收到指令，正在执行本项验收。",
  "simulation": "演示控制", "advance": "推进一步", "advanceDescription": "结算一个当前工单，观察下一项如何补位。", "reset": "重置此目标", "resetAll": "重新开始样例", "pause": "暂停派工", "resume": "继续派工",
  "paused": "派工已暂停", "pausedNote": "已暂停新的派工，正在执行的工作区可继续完成。", "resumedNote": "已恢复派工，有空位时就绪工单会继续执行。",
  "scopeNote": "这条要求已记入当前协调目标。", "sentPrefix": "已为", "sentSuffix": "登记指令。", "receivedSuffix": "已接收指令。",
  "finishedText": "已提交模拟验收结果。", "startedText": "获得执行名额。", "finalNote": "10 个工作区的必需项均已通过，支付链路联合验收已完成。",
  "finalSingle": "当前目标的全部必需项已完成。", "latest": "最近更新", "unchanged": "暂无新的工作区动态。", "goalComplete": "目标已完成", "events": "动态记录",
  "overview": "目标概况", "completedText": "项已交付", "needsAction": "项待处理", "attentionMetric": "待处理", "dismiss": "收起", "openStatus": "展开状态面板", "appearance": "切换明暗主题", "guide": "演示说明",
  "guideTitle": "试着走一遍协调流程", "guideOne": "打开一条工单，查看工作区实际收到的指令。", "guideTwo": "对账单样本选择“批准一次”，观察它先进入队列。", "guideThree": "点击“推进一步”，看一个工作区完成、下一个补位。",
  "keyboard": "拖动调整两栏宽度，也可用左右方向键。", "resolve": "处理审批", "retryFilter": "查看所有工单", "connected": "模拟数据", "initialAssign": "已派发本轮首批指令", "initialAsk": "提交样本读取请求", "initialDone": "已完成监测基线核对", "activityEmpty": "新目标的活动会显示在这里。",
  "runningMax": "当前名额已满", "goalTools": "更多目标操作", "onlyDemo": "本地演示，无真实执行", "goConversation": "返回协调对话",
  "workspaces": {
    "gateway": ["api-gateway", "核对回调路由", "验证支付与退款回调能从网关到达约定的处理入口。"],
    "merchant": ["merchant-web", "检查商户端回执", "验证商户后台可以查看支付回执，并重新打开对应账单。"],
    "payments": ["payment-core", "验证退款状态流转", "复核退款完成与失败分支，交付可用于联调的支付服务版本。"],
    "orders": ["order-service", "比对订单状态", "对照支付回调检查订单状态，核验重复回调不会重复入账。"],
    "reports": ["reporting", "检查日报汇总", "验证退款金额在当日汇总与明细中一致。"],
    "audit": ["billing-audit", "比对脱敏账单样本", "读取一份授权的脱敏样本，比对退款回调与实际入账金额。"],
    "mobile": ["mobile-client", "核对移动端退款结果", "检查退款结果页与订单详情的展示是否一致。"],
    "docs": ["developer-docs", "核对接口示例", "核对示例回调字段和错误码是否与当前接口一致。"],
    "joint": ["integration", "运行跨工作区联调", "使用网关和支付服务交付的实际版本验证退款回调与入账。"],
    "monitor": ["observability", "确认监测基线", "核验验收环境的错误率与延迟监测基线。"]
  }
}
```
