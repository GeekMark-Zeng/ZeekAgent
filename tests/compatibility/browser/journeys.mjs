// Calls are indexed from zero. The host's implicit initial navigation is separate.
const action = (name, args = {}) => ({ tool: "browser_" + name, arguments: args });
export const views = [
  { viewport: "desktop", width: 1280, height: 800 },
  { viewport: "narrow", width: 390, height: 844 },
];
const resize = ({ width, height }) => action("resize", { width, height });
const geometry = ({ width, height }) => action("check_viewport", { width, height, no_horizontal_overflow: true });
const tap = (target) => action("tap", { target });

function savedState({
  level = 0,
  name = "Dawn Quay",
  phase = "playing",
  column,
  row = 1,
  steps,
  limit = 8,
  rescued = 0,
  needed = 1,
  tide = "low",
  wins = 0,
}) {
  return action("verify_expression", {
    function: String.raw`() => {
      const text=id=>document.getElementById(id).textContent;
      const saved=JSON.parse(localStorage.getItem('patrol.route.v1'));
      const t=saved.turn, record=saved.records[saved.level];
      return {chart:text('location'), phase:document.getElementById('message').dataset.phase,
        position:text('position'),moves:text('steps'),rescued:text('count'),tide:text('tide'),
        saved:[saved.level,t.x,t.y,t.steps,t.rescued.length,t.tide,saved.phase],
        undoDepth:saved.log.length,wins:record?.wins ?? 0,best:record?.best ?? null,warning:text('storage')};
    }`,
    expected: {
      chart: name,
      phase,
      position: "Column " + column + " \u00b7 Row " + row,
      moves: steps + " / " + limit,
      rescued: rescued + " / " + needed,
      tide,
      saved: [level, column - 1, row - 1, steps, rescued, tide, phase],
      undoDepth: steps,
      wins,
      best: wins ? steps : null,
      warning: "",
    },
  });
}

export function journey(view) {
  const playing = { column: 2, steps: 1, tide: "high" };
  const paused = savedState({ ...playing, phase: "paused" });
  const initial = savedState({ column: 1, steps: 0 });
  const pickedUp = savedState({ column: 3, steps: 2, rescued: 1 });
  const victory = savedState({
    level: 2,
    name: "Last Light",
    phase: "won",
    column: 1,
    row: 2,
    steps: 12,
    limit: 12,
    rescued: 2,
    needed: 2,
    wins: 1,
  });
  const calls = [resize(view), action("reload"), geometry(view)],
    pairs = [],
    touched = [];
  function observe(text, expected) {
    const visible = action("verify_text_visible", { text });
    touched.push(calls.length);
    calls.push(visible);
    if (expected) {
      pairs.push([calls.length, calls.length + 3]);
      calls.push(expected, action("reload"), visible, expected);
    }
  }
  function travel(route) {
    for (const key of route) calls.push(tap('[data-dir="' + key + '"]'));
  }

  calls.push(tap('#routes [aria-label="Start Dawn Quay"]'));
  observe("Dawn Quay");
  travel("E");
  const first = savedState(playing);
  observe(first.arguments.expected.position, first);
  calls.push(tap("#pause"));
  observe("Paused. Resume to continue.", paused);
  // Even the keyboard must leave the restored pause unchanged.
  calls.push(action("press_key", { key: "ArrowRight" }), paused, tap("#pause"));
  observe("Pick up the survivors.");
  calls.push(tap("#undo"));
  observe(initial.arguments.expected.position);
  calls.push(initial);
  travel("EE");
  observe(pickedUp.arguments.expected.position, pickedUp);
  travel("WW");
  const won = "Rescue complete! Wins: 1";
  observe(won);
  for (const [route, end] of [
    ["SSEEENNWESSWWWNN", null],
    ["ENEESSWSWWNN", victory],
  ]) {
    calls.push(tap("#next"));
    travel(route);
    observe(won, end);
  }
  calls.push(geometry(view));
  return { calls, pairs, touched };
}

export function proposal(criteria, inputs, { pairs, touched }) {
  const refs = { process_ids: ["archived"], dependency_paths: inputs };
  const acceptance_items = criteria.map(({ id, requirement, persistent }) => {
    const evidence = persistent
      ? "Movement, pause, a rescued passenger and last-move victory survive reload."
      : "A single tap moves once, pauses, resumes and undoes through real controls.";
    const indices = persistent ? pairs.flat() : touched;
    return {
      criterion_id: id,
      requirement,
      status: "passed",
      evidence,
      ...refs,
      scenario: {
        given: "The game opened on a fresh isolated Chromium page.",
        when: "Tap the controls, reload in place and complete the three fixed routes.",
        then: evidence,
        observed: evidence,
        oracle: "The original rule sheet and unmodified charts specify these transitions.",
        assertions: indices.map((browser_step) => ({ process_id: "archived", browser_step })),
      },
    };
  });
  // The independent verifier replaces the placeholders with the witnessed
  // execution ID and rejects this proposal unless every reference resolves.
  return {
    status: "passed",
    summary: "Check the submitted P4 evidence.",
    findings: [],
    affected_paths: [],
    ...refs,
    acceptance_items,
  };
}

export function board(view) {
  const calls = [resize(view), geometry(view)];
  const click = (target) => action("click", { target });
  const type = (target, text) => action("type", { target, text });
  const select = (target, label) => action("select_option", { target, labels: [label] });
  for (const [name, duration] of [
    ["Research", 2],
    ["Design", 3],
    ["Build", 4],
  ]) {
    calls.push(
      click("#new-task-btn"),
      type("#task-title", name),
      type("#task-duration", String(duration)),
      click("#task-form button[type=submit]"),
    );
  }
  for (const [from, to] of [
    ["Research", "Design"],
    ["Design", "Build"],
  ]) {
    calls.push(
      select("#prerequisite-select", from),
      select("#dependent-select", to),
      click("#connect-form button[type=submit]"),
    );
  }
  const names = action("verify_list_visible", {
    target: "#connection-list",
    item_role: "button",
    items: ["Remove Research to Design connection", "Remove Design to Build connection"],
  });
  const length = action("verify_expression", {
    function: "()=>Number.parseInt(document.querySelector('#critical-duration').textContent,10)",
    expected: 9,
  });
  const steps = [0, 1, 3, 4].map((offset) => calls.length + offset);
  calls.push(names, length, action("reload"), names, length, geometry(view));
  return { calls, steps };
}
