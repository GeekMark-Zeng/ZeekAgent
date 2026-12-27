// Runs inside the sandboxed Studio renderer only when attached by the opt-in UI benchmark.
function installMixedViews() {
  const frames = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  const wait = async (read, name, limit = 45000) => {
    const deadline = performance.now() + limit;
    while (performance.now() < deadline) {
      const value = read();
      if (value) return value;
      await new Promise((done) => setTimeout(done, 16));
    }
    throw Error("Timed out waiting for " + name);
  };
  const all = (selector) => [...document.querySelectorAll(selector)];
  const named = (selector, text) => all(selector).find((item) => item.textContent.trim() === text);
  const visible = (item) =>
    item && item.getBoundingClientRect().width > 0 && item.getBoundingClientRect().height > 0;
  const openSession = async (name) => {
    const row = await wait(() => named("button.session-open", name), name);
    row.click();
    await wait(() => named(".session-item.selected button.session-open", name), "selected " + name);
  };
  const historyFacts = () => {
    const messages = all(".message");
    const viewport = document.querySelector(".change-text-window");
    const spacer = viewport?.querySelector(".change-text-spacer");
    const line = viewport?.querySelector(".code-line:not(.placeholder)");
    return {
      messages: messages.length,
      first: messages.some((item) => item.textContent.includes("Synthetic history item 1:")),
      last: messages.some((item) => item.textContent.includes("Synthetic history item 240:")),
      renderedRows: viewport?.querySelectorAll(".code-line:not(.placeholder)").length ?? 0,
      diffRows: line?.offsetHeight ? Math.round(spacer.offsetHeight / line.offsetHeight) : 0,
    };
  };
  const historyName = "Mixed load - long history";
  async function openHistory() {
    (await wait(() => document.querySelector(".brand-mark"), "home")).click();
    await openSession(historyName);
    await wait(() => document.querySelectorAll(".message").length >= 480, "480 mounted messages");
    const inspector = document.querySelector(".inspector-toggle");
    if (inspector?.getAttribute("aria-expanded") === "false") inspector.click();
    const changes = await wait(() => document.querySelector('[data-dock-tab="changes"]'), "changes tab");
    changes.focus();
    changes.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    const task = await wait(
      () => document.querySelector('.change-source-tabs [id$="-agent"]'),
      "latest task tab",
    );
    task.click();
    const file = await wait(() => named(".change-tree-name", "large-report.md"), "large-report.md");
    file.closest("button").click();
    await wait(
      () => document.querySelector(".change-text-window .code-line code")?.textContent.includes("000000 |"),
      "first line of the large diff",
    );
    return historyFacts();
  }
  async function scrollHistory(end) {
    const viewport = document.querySelector(".change-text-window");
    const history = document.querySelector(".message-scroll");
    if (!visible(viewport) || !visible(history)) throw Error("Both the history and diff must remain open");
    history.scrollTop = end ? history.scrollHeight : 0;
    viewport.scrollTop = end ? viewport.scrollHeight : 0;
    const expected = end ? "039999 | after" : "000000 | before";
    await wait(
      () => all(".change-text-window .code-line code").some((row) => row.textContent.includes(expected)),
      "actual diff content at " + expected,
    );
    await frames();
    return { end, expected, rows: viewport.querySelectorAll(".code-line:not(.placeholder)").length };
  }
  async function switchWorkspace() {
    await openSession("Mixed load - task 2");
    await wait(
      () =>
        document.querySelector(".conversation-layout") &&
        !all(".message.user").some((message) => message.textContent.includes("Synthetic history item ")),
      "new workspace conversation",
    );
    return openHistory();
  }
  async function openBoard() {
    const rail = await wait(
      () => document.querySelector('.rail-link[aria-label="HyperAgent"]'),
      "HyperAgent",
    );
    rail.click();
    (await wait(() => document.querySelector(".hyper-objective-title"), "objective picker")).click();
    (await wait(() => document.querySelector(".hyper-history-row"), "registered objective")).click();
    const drawer = document.querySelector(
      '.hyper-toolbar button[aria-haspopup="dialog"][aria-expanded="false"]',
    );
    if (drawer && !document.querySelector(".hyper-activity-panel")) drawer.click();
    return wait(() => {
      const rows = all(".hyper-activity-item button.hyper-activity-row");
      return rows.length === 20 && rows.map((row) => row.querySelector("strong").textContent);
    }, "twenty work items");
  }
  let measurement;
  const observations = { interaction: [], frames: [], measured: [] };
  const installed = [];
  function observePerformance(type, capture) {
    if (!PerformanceObserver.supportedEntryTypes.includes(type)) return;
    const observer = new PerformanceObserver((list) => list.getEntries().forEach(capture));
    observer.observe({ type, ...(type === "event" && { durationThreshold: 16 }) });
    installed.push({ observer, capture });
  }
  function startTiming() {
    observePerformance("event", (entry) => {
      if (!["click", "pointerdown", "pointerup"].includes(entry.name)) return;
      observations.interaction.push({
        type: entry.name,
        interaction: entry.interactionId,
        start: entry.startTime,
        duration: entry.duration,
        processingMs: entry.processingEnd - entry.processingStart,
      });
    });
    observePerformance("long-animation-frame", (entry) => {
      observations.frames.push({
        start: entry.startTime,
        duration: entry.duration,
        blocking: entry.blockingDuration,
        layoutStart: entry.styleAndLayoutStart,
        scripts: entry.scripts.map((script) => ({
          file: script.sourceURL?.split("/").at(-1),
          offset: script.sourceCharPosition,
          name: script.sourceFunctionName,
          duration: script.duration,
          layout: script.forcedStyleAndLayoutDuration,
        })),
      });
    });
  }
  async function readTiming() {
    // Sample the idle clock *after* the measured clicks, keeping the original
    // cold click and its two-frame observation unchanged.
    const ticks = [];
    for (let i = 0; i < 13; i++) ticks.push(await new Promise(requestAnimationFrame));
    for (const { observer, capture } of installed) {
      observer.takeRecords().forEach(capture);
      observer.disconnect();
    }
    return {
      intervals: ticks.slice(1).map((tick, index) => tick - ticks[index]),
      events: observations.measured.map(({ start, end }) => ({
        timings: observations.interaction.filter((e) => e.start >= start - 0.1 && e.start <= end),
        frames: observations.frames.filter((f) => f.start + f.duration >= start && f.start <= end),
      })),
    };
  }
  async function prepareClick(outcome) {
    const back = document.querySelector(".hyper-activity-header > button:not(.hyper-activity-filter)");
    if (back) back.click();
    const row = await wait(() => named(".hyper-activity-description strong", outcome)?.closest("button"), outcome);
    if (!row.dataset.activityId || document.querySelector(".hyper-activity-detail")) {
      throw Error("Expected the work item list before opening " + outcome);
    }
    row.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    await frames();
    const rect = row.getBoundingClientRect();
    const x = Math.floor(rect.left + rect.width / 2);
    const y = Math.floor(rect.top + rect.height / 2);
    if (!row.contains(document.elementFromPoint(x, y))) throw Error("Work item is obscured: " + outcome);
    measurement = new Promise((resolve, reject) => {
      let commits;
      const deadline = setTimeout(() => {
        commits?.disconnect();
        reject(Error("No visible detail for " + outcome));
      }, 8000);
      row.addEventListener(
        "pointerdown",
        (event) => {
          if (!event.isTrusted) {
            clearTimeout(deadline);
            reject(Error("Expected a native pointer event"));
            return;
          }
          let feedback;
          let shell;
          let frameIntervalMs;
          const queueMs = performance.now() - event.timeStamp;
          // Observe the DOM separately without reading layout or changing the two-frame gate.
          const root = row.closest(".hyper-activity-panel");
          let shellCommitMs;
          let detailCommitMs;
          commits = new MutationObserver(() => {
            if (row.isConnected || !root.querySelector(".hyper-activity-header > button:not(.hyper-activity-filter)"))
              return;
            shellCommitMs ??= performance.now() - event.timeStamp;
            if (root.querySelector(".hyper-activity-detail")?.textContent.includes(outcome)) {
              detailCommitMs = performance.now() - event.timeStamp;
              commits.disconnect();
            }
          });
          commits.observe(root, { childList: true, characterData: true, subtree: true });
          let feedbackQueued = false;
          const observe = (tick) => {
            const panel = document.querySelector(".hyper-activity-panel");
            const expanded = !row.isConnected &&
              visible(panel?.querySelector(".hyper-activity-header > button:not(.hyper-activity-filter)"));
            if (expanded && !feedbackQueued) {
              shell = performance.now() - event.timeStamp;
              feedbackQueued = true;
              requestAnimationFrame((paint) => {
                feedback = performance.now() - event.timeStamp;
                frameIntervalMs = paint - tick;
              });
            }
            const detail = panel?.querySelector(".hyper-activity-detail");
            if (expanded && visible(detail) && detail.textContent.includes(outcome)) {
              const contentMs = performance.now() - event.timeStamp;
              // The second frame follows a render opportunity for the verified content.
              requestAnimationFrame(() => {
                clearTimeout(deadline);
                commits.disconnect();
                observations.measured.push({ start: event.timeStamp, end: performance.now() });
                resolve({
                  outcome,
                  trusted: event.isTrusted,
                  clickStartMs: performance.timeOrigin + event.timeStamp,
                  queueMs,
                  shellCommitMs,
                  detailCommitMs,
                  shellMs: shell,
                  frameIntervalMs,
                  contentMs,
                  expandedMs: feedback,
                  detailMs: performance.now() - event.timeStamp,
                });
              });
            } else if (performance.now() - event.timeStamp < 8000) requestAnimationFrame(observe);
          };
          requestAnimationFrame(observe);
        },
        { once: true },
      );
    });
    return { id: row.dataset.activityId, x, y };
  }
  globalThis.hyperMixed = {
    openHistory,
    scrollHistory,
    historyFacts,
    openBoard,
    switchWorkspace,
    prepareClick,
    startTiming,
    readTiming,
    measured: () => measurement,
    diagnostic: () => ({
      title: document.title,
      text: document.body.innerText.slice(-1800),
      tabs: all("[data-dock-tab]").map((tab) => tab.dataset.dockTab),
      messages: document.querySelectorAll(".message").length,
      tasks: document.querySelectorAll(".hyper-activity-item .hyper-activity-row").length,
    }),
  };
}

module.exports = { installMixedViews };
