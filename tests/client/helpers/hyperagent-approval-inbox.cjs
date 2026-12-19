// Observe a production Studio window without changing its preload or its event subscription.
const { app, BaseWindow, ipcMain } = require("electron");
const fs = require("node:fs/promises");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { checkPackagedStudio } = require("./check-packaged-studio.cjs");

const root = process.env.STUDIO_NOTICE_ROOT;
const bundle = process.env.STUDIO_NOTICE_APP;
const studio = path.resolve(__dirname, "../../..");
if (!path.isAbsolute(root) || !path.isAbsolute(bundle)) throw Error("Missing notification benchmark paths");

async function mark(name, data) {
  const file = path.join(root, name + ".json");
  await fs.writeFile(file + ".pending", JSON.stringify(data));
  await fs.rename(file + ".pending", file);
}

async function observeInbox() {
  const wait = async (read, label) => {
    const end = performance.now() + 30000;
    while (performance.now() < end) {
      const value = read();
      if (value) return value;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    throw Error("Timed out waiting for " + label);
  };
  (await wait(() => document.querySelector('.rail-link[aria-label="HyperAgent"]'), "HyperAgent navigation")).click();
  (await wait(() => document.querySelector(".hyper-objective-title"), "objective picker")).click();
  (await wait(() => document.querySelector(".hyper-history-row"), "registered objective")).click();
  const log = await wait(() => {
    const panel = document.querySelector('.hyper-dialogue [role="log"]');
    return panel?.querySelector(".message.user")?.textContent.includes("Inspect") && panel;
  }, "ledger conversation");
  const seen = new Set();
  const observations = [];
  globalThis.takeNoticePaints = () => {
    if (!log.isConnected) throw Error("The active transcript was detached while observing approval buttons");
    return observations.splice(0);
  };
  globalThis.stalledNoticeDetails = () => ({
    connected: log.isConnected,
    focused: document.hasFocus(),
    top: log.scrollTop,
    height: log.clientHeight,
    extent: log.scrollHeight,
    actions: Array.from(log.querySelectorAll("button.hyper-reply-link")).map(button => {
      const rect = button.getBoundingClientRect();
      const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
      const label = button.closest(".message")?.querySelector(".hyper-reply-excerpt p[data-no-i18n]")?.textContent;
      return { label, seen: seen.has(label), disabled: button.disabled,
        bounds: rect.toJSON(), hit: hit?.className, clickable: button.contains(hit) };
    }),
  });
  function scan() {
    for (const item of log.querySelectorAll('.message.assistant[data-message-id^="notice-"]')) {
      const label = item.querySelector(".hyper-reply-excerpt p[data-no-i18n]")?.textContent.trim();
      if (!label?.startsWith("ledger_check_") || seen.has(label)) continue;
      const button = item.querySelector("button.hyper-reply-link");
      if (!button) continue;
      const rect = button.getBoundingClientRect();
      const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
      if (!rect.width || button.disabled || !button.contains(hit)) continue;
      seen.add(label);
      observations.push({
        label,
        painted: performance.timeOrigin + performance.now(),
        published: item.closest(".hyper-chat-entry").dataset.instant,
      });
    }
  }
  let scheduled = false;
  const schedule = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      scheduled = false;
      scan();
    }));
  };
  // A card can become clickable on the final scroll or resize after the DOM has settled.
  log.addEventListener("scroll", schedule, { passive: true });
  const resize = new ResizeObserver(schedule);
  resize.observe(log);
  resize.observe(log.querySelector(".message-scroll-content"));
  new MutationObserver(schedule).observe(log, {
    childList: true, subtree: true, characterData: true, attributes: true,
  });
  schedule();
  return { rendererNode: [typeof process, typeof require], viewport: [innerWidth, innerHeight] };
}

app.on("web-contents-created", (_event, contents) => {
  contents.on("did-finish-load", () => {
    if (!contents.getURL().startsWith("studio://app/")) return;
    (async () => {
      const window = BaseWindow.getAllWindows().find((value) => value.studioContents === contents);
      if (!window) throw Error("Expected a Studio-owned window");
      let acknowledgements = 0;
      const observeAck = event => { if (event.sender === contents) acknowledgements++; };
      ipcMain.on("studio:ack", observeAck);
      contents.once("destroyed", () => ipcMain.removeListener("studio:ack", observeAck));
      window.setSize(1080, 760);
      window.show();
      window.focus();
      const facts = await contents.executeJavaScript("(" + observeInbox.toString() + ")()");
      const sandbox = app.getAppMetrics().find((entry) => entry.pid === contents.getOSProcessId())?.sandboxed;
      const bundleFiles = await checkPackagedStudio(studio, bundle);
      await mark("inbox-ready", { ...facts, sandbox, bundleFiles });
      let observed = 0;
      let lastProgress = Date.now();
      let captured = false;
      while (!contents.isDestroyed()) {
        const painted = await contents.executeJavaScript("globalThis.takeNoticePaints()");
        for (const row of painted) await mark(row.label, { ...row, acknowledgements });
        const before = observed;
        observed += painted.length;
        if (observed > before) lastProgress = Date.now();
        if (!captured && Date.now() - lastProgress > 3000) {
          captured = true;
          await mark("stalled-inbox", await contents.executeJavaScript("globalThis.stalledNoticeDetails()"));
          await fs.writeFile(path.join(root, "stalled-inbox.jpg"), (await contents.capturePage()).toJPEG(90));
        }
        if (before < 2 && observed >= 2) {
          await fs.writeFile(path.join(root, "pending-approvals.jpg"), (await contents.capturePage()).toJPEG(88));
        }
        await sleep(20);
      }
    })().catch((error) => { if (!contents.isDestroyed()) void mark("inbox-failure", { error: String(error) }); });
  });
});
require(path.join(studio, "dist-desktop/main.cjs"));
