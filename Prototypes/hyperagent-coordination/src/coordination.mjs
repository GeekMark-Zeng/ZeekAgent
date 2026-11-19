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
  return { id, status, readyAt: ORDER.indexOf(id), resume: false };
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
    clock: 14 * 60 + 35,
    lastDispatch: 1,
    tasks: ORDER.map((id, index) => item(id, statuses[index])),
    messages: [
      { id: 1, kind: "user", key: "releaseRequest", time: "14:32" },
      { id: 2, kind: "plan", key: "releasePlan", time: "14:33" },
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

function applyAction(goal, action) {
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
          complete: tasks.every((task) => task.status === "done"),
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
    case "send": {
      const value = action.text.trim();
      if (!value) return goal;
      if (!goal.tasks.length) {
        if (!ORDER.includes(action.id)) return goal;
        const task = { ...item(action.id, "queued"), original: value, custom: value };
        const accepted = append({ ...goal, title: value, tasks: [task] }, { kind: "user", text: value });
        return append(accepted, { kind: "sent", taskId: action.id });
      }
      if (action.id && !goal.tasks.some((task) => task.id === action.id && task.status !== "done")) return goal;
      const accepted = append(goal, { kind: "user", text: value, taskId: action.id });
      if (!action.id) return append(accepted, { kind: "notice", key: "scopeNote" });
      return append(
        {
          ...accepted,
          tasks: accepted.tasks.map((task) => (task.id === action.id ? { ...task, custom: value } : task)),
        },
        { kind: "sent", taskId: action.id },
      );
    }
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
  const eligible = goal.tasks.filter(
    (task) => task.status === "dependency" && DEPENDENCIES[task.id].every((id) => done.has(id)),
  );
  if (!eligible.length) return goal;
  return {
    ...goal,
    tasks: goal.tasks.map((task) =>
      eligible.includes(task) ? { ...task, status: "queued", readyAt: goal.clock } : task,
    ),
  };
}

export function coordinate(goals, activeId, action) {
  let index = goals.findIndex((goal) => goal.id === activeId);
  if (index < 0) return goals;
  if (action.type === "advance" && !counts(goals[index].tasks).running) {
    index = goals.findIndex((goal) => counts(goal.tasks).running);
    if (index < 0) return goals;
  }
  const changed = applyAction(goals[index], action);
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
      tasks: goal.tasks.map((item) => (item === task ? { ...item, status: "running" } : item)),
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
