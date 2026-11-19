import { coordinatorBinding, readIntent, requestedExecution, requiresLocalSources } from "./routing.mjs";

export const CAPACITY = 5;
export const ORDER = [
  "gateway",
  "merchant",
  "payments",
  "orders",
  "reports",
  "audit",
  "mobile",
  "docs",
  "joint",
  "monitor",
];
export const DEPENDENCIES = { joint: ["gateway", "payments"] };

function item(id, status) {
  const admitted = ["running", "done", "approval"].includes(status);
  return {
    id,
    status,
    readyAt: ORDER.indexOf(id),
    resume: false,
    currentModel: admitted ? "worker/coder" : null,
    permission: id === "gateway" ? "workspaceFull" : "readonly",
  };
}

export function initialGoal() {
  const statuses = [
    "running",
    "running",
    "running",
    "running",
    "running",
    "approval",
    "queued",
    "queued",
    "dependency",
    "done",
  ];
  return {
    id: "release",
    titleKey: "releaseTitle",
    title: "",
    paused: false,
    pendingInput: null,
    clock: 14 * 60 + 35,
    lastDispatch: 1,
    tasks: ORDER.map((id, index) => ({ ...item(id, statuses[index]), dependencies: DEPENDENCIES[id] ?? [] })),
    messages: [
      { id: 1, kind: "user", key: "releaseRequest", time: "14:32" },
      { id: 2, kind: "plan", key: "releasePlan", time: "14:33", modelRef: "local/qwen" },
      { id: 3, kind: "attention", taskId: "audit", time: "14:35" },
    ],
  };
}

export function newGoal(id) {
  return {
    id,
    titleKey: "untitled",
    title: "",
    paused: false,
    pendingInput: null,
    clock: 14 * 60 + 35,
    lastDispatch: 0,
    tasks: [],
    messages: [],
  };
}

export function counts(tasks) {
  const base = { approval: 0, running: 0, queued: 0, dependency: 0, blocked: 0, done: 0 };
  for (const task of tasks) base[task.status] += 1;
  return base;
}

function append(goal, message) {
  const clock = goal.clock + 1;
  const time = [Math.floor(clock / 60) % 24, clock % 60].map((v) => String(v).padStart(2, "0")).join(":");
  return {
    ...goal,
    clock,
    messages: [...goal.messages, { ...message, time, id: (goal.messages.at(-1)?.id ?? 0) + 1 }],
  };
}

function submitInput(goal, action, catalog) {
  const replay = action.type === "retry";
  const pending = goal.pendingInput;
  if (replay && (pending?.reason !== "model" || (action.inputId !== undefined && action.inputId !== pending.id)))
    return goal;
  const text = (replay ? pending.text : action.text)?.trim();
  if (!text) return goal;
  const accepted = replay
    ? goal
    : append({ ...goal, title: goal.title || (goal.titleKey === "untitled" ? text : "") }, { kind: "user", text });
  const inputId = pending?.id ?? accepted.messages.at(-1).id;
  const intent = replay ? pending.intent : readIntent(goal, text, catalog);
  if (intent.kind === "cancel")
    return append({ ...accepted, pendingInput: null }, { kind: "notice", key: "cancelledRequest" });
  if (intent.kind === "pending") {
    const noticeId = accepted.messages.at(-1).id + 1;
    return append(
      { ...accepted, pendingInput: { ...pending, noticeId } },
      { kind: "reminder", key: pending.key, inputId },
    );
  }
  if (intent.kind === "status") {
    const tasks = intent.ids.length ? goal.tasks.filter((task) => intent.ids.includes(task.id)) : goal.tasks;
    return append(accepted, { kind: "status", ids: intent.ids, totals: counts(tasks) });
  }
  if (intent.kind === "pause") {
    return append(
      { ...accepted, paused: intent.paused },
      { kind: "notice", key: intent.paused ? "pausedNote" : "resumedNote" },
    );
  }
  if (intent.kind === "notice" && intent.key !== "scopeNote") return append(accepted, intent);
  const binding = coordinatorBinding(action.model, catalog.models);
  const ids = intent.kind === "release" ? ORDER : (intent.ids ?? []);
  const instruction = intent.text || text;
  const restricted = requiresLocalSources(instruction, ids, catalog);
  if (!binding || (!binding.local && restricted)) {
    const key = binding ? "routeRestricted" : "modelUnavailable";
    return append(
      {
        ...accepted,
        pendingInput: {
          reason: "model",
          key,
          text: instruction,
          id: inputId,
          noticeId: accepted.messages.at(-1).id + 1,
          intent,
        },
      },
      { kind: "modelBlocked", key, inputId },
    );
  }
  const modelRef = binding.ref;
  if (intent.kind === "notice") return append(accepted, { ...intent, modelRef });
  if (intent.kind === "ask") {
    return append(
      {
        ...accepted,
        pendingInput: {
          reason: "target",
          text: instruction,
          id: inputId,
          candidates: ids,
          confirmed: intent.confirmed,
        },
      },
      { kind: "clarification", candidates: ids, inputId, modelRef },
    );
  }
  const tasks = [...goal.tasks];
  const settingsIds = [];
  const assignmentIds = [];
  const plannedSettings = { ...goal.plannedSettings };
  const preparedIds = [];
  for (const id of ids) {
    const index = tasks.findIndex((task) => task.id === id);
    const previous = tasks[index];
    const original =
      intent.kind === "release" ? catalog.workspaces[id][2] : (intent.instructions?.[id] ?? instruction);
    const execution = requestedExecution(original, catalog);
    if (execution?.blocked)
      return append({ ...accepted, pendingInput: null }, { kind: "notice", key: execution.blocked, modelRef });
    const settings = { ...plannedSettings[id] };
    if (execution?.nextModel) settings.nextModel = execution.nextModel;
    if (execution?.readonly) settings.permission = "readonly";
    if (!previous && execution && !execution.includesWork) {
      plannedSettings[id] = settings;
      preparedIds.push(id);
      continue;
    }
    const next = previous
      ? { ...previous, ...settings }
      : { ...item(id, "queued"), ...settings, original, readyAt: accepted.clock };
    delete plannedSettings[id];
    if (intent.kind === "release" && DEPENDENCIES[id]) next.dependencies = DEPENDENCIES[id];
    if (execution) settingsIds.push(id);
    if (!execution || execution.includesWork) {
      assignmentIds.push(id);
      if (previous) {
        next.custom = original;
        if (next.status === "done")
          Object.assign(next, { status: "queued", readyAt: accepted.clock, currentModel: null, resume: false });
      }
    }
    if (index < 0) tasks.push(next);
    else tasks[index] = next;
  }
  let updated = { ...accepted, tasks, plannedSettings, pendingInput: null, lastTargets: ids };
  if (preparedIds.length) updated = append(updated, { kind: "notice", key: "preparedSettings", modelRef });
  if (settingsIds.length)
    updated = append(updated, { kind: "executionSettings", ids: settingsIds, inputId, modelRef });
  if (assignmentIds.length) updated = append(updated, { kind: "sent", ids: assignmentIds, inputId, modelRef });
  return updated;
}

function applyAction(goal, action, catalog) {
  switch (action.type) {
    case "advance": {
      const first = goal.tasks.find((task) => task.status === "running");
      if (!first) return goal;
      const tasks = goal.tasks.map((task) => (task === first ? { ...task, status: "done" } : task));
      return append(
        { ...goal, tasks },
        {
          kind: "milestone",
          taskId: first.id,
          started: [],
          complete: !goal.pendingInput && tasks.every((task) => task.status === "done"),
        },
      );
    }
    case "review": {
      if (!goal.tasks.some((task) => task.id === action.id && task.status === "approval")) return goal;
      const tasks = goal.tasks.map((task) =>
        task.id === action.id
          ? { ...task, status: action.allow ? "queued" : "blocked", readyAt: goal.clock + 1, resume: action.allow }
          : task,
      );
      return append({ ...goal, tasks }, { kind: "decision", taskId: action.id, allow: action.allow });
    }
    case "pause": {
      if (!goal.tasks.some((task) => task.status !== "done")) return goal;
      const paused = !goal.paused;
      return append({ ...goal, paused }, { kind: "notice", key: paused ? "pausedNote" : "resumedNote" });
    }
    case "send":
    case "retry":
      return submitInput(goal, action, catalog);
    case "reset": {
      if (goal.id !== "release") return newGoal(goal.id);
      const seed = initialGoal();
      return {
        ...seed,
        tasks: seed.tasks.map((task) => (task.status === "running" ? { ...task, status: "queued" } : task)),
      };
    }
    default:
      return goal;
  }
}

function readyDependencies(goal) {
  const done = new Set(goal.tasks.filter((task) => task.status === "done").map((task) => task.id));
  const tasks = goal.tasks.map((task) => {
    if (!task.dependencies?.length) return task;
    const ready = task.dependencies.every((id) => done.has(id));
    if (ready && task.status === "dependency") return { ...task, status: "queued", readyAt: goal.clock };
    if (!ready && ["running", "done", "queued"].includes(task.status))
      return { ...task, status: "dependency", currentModel: null };
    return task;
  });
  return tasks.every((task, i) => task === goal.tasks[i]) ? goal : { ...goal, tasks };
}

export function coordinate(goals, activeId, action, catalog) {
  let index = goals.findIndex((goal) => goal.id === activeId);
  if (index < 0) return goals;
  if (action.type === "advance" && !counts(goals[index].tasks).running) {
    index = goals.findIndex((goal) => counts(goal.tasks).running);
    if (index < 0) return goals;
  }
  const changed = applyAction(goals[index], action, catalog);
  if (changed === goals[index]) return goals;
  const next = goals.map((goal, i) => (i === index ? readyDependencies(changed) : goal));
  const busy = new Set(
    next.flatMap((goal) => goal.tasks.filter((task) => task.status === "running").map((task) => task.id)),
  );
  let turn = Math.max(...next.map((goal) => goal.lastDispatch));
  const started = new Map();
  while (busy.size < CAPACITY) {
    const eligible = next.filter(
      (goal) => !goal.paused && goal.tasks.some((task) => task.status === "queued" && !busy.has(task.id)),
    );
    if (!eligible.length) break;
    const goal = eligible.reduce((oldest, candidate) =>
      candidate.lastDispatch < oldest.lastDispatch ? candidate : oldest,
    );
    const task = goal.tasks
      .filter((item) => item.status === "queued" && !busy.has(item.id))
      .reduce((first, candidate) => (candidate.readyAt < first.readyAt ? candidate : first));
    busy.add(task.id);
    started.set(goal.id, [...(started.get(goal.id) ?? []), task.id]);
    next[next.indexOf(goal)] = {
      ...goal,
      lastDispatch: ++turn,
      tasks: goal.tasks.map((item) =>
        item === task
          ? { ...item, status: "running", currentModel: item.currentModel ?? item.nextModel ?? "worker/coder" }
          : item,
      ),
    };
  }
  return next.map((goal, i) => {
    const added = started.get(goal.id);
    if (!added || (action.type === "reset" && i === index)) return goal;
    if (i === index && action.type === "advance") {
      return { ...goal, messages: [...goal.messages.slice(0, -1), { ...goal.messages.at(-1), started: added }] };
    }
    return append(goal, { kind: "dispatch", started: added });
  });
}

export function chatEntries(messages) {
  const entries = [];
  for (const message of messages) {
    const previous = entries.at(-1);
    if (message.kind === "milestone" && previous?.kind === "milestone") {
      entries[entries.length - 1] = {
        ...message,
        id: previous.id,
        finished: [...previous.finished, message.taskId],
        started: [...previous.started, ...message.started],
      };
    } else {
      entries.push(message.kind === "milestone" ? { ...message, finished: [message.taskId] } : message);
    }
  }
  return entries;
}
