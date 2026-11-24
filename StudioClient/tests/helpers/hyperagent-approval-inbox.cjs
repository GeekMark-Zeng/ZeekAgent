// Observe a production Studio window without changing its preload or its event subscription.
const { app, BaseWindow } = require("electron");
const fs = require("node:fs/promises");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { checkPackagedStudio } = require("./check-packaged-studio.cjs");

const root = process.env.STUDIO_NOTICE_ROOT;
const bundle = process.env.STUDIO_NOTICE_APP;
const studio = path.resolve(__dirname, "../..");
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
  (await wait(() => document.querySelector(".hyper-notice-trigger button"), "notification bell")).click();
  const filters = ".hyper-notice-inbox .hyper-notice-filters button";
  (await wait(() => Array.from(document.querySelectorAll(filters)).at(2), "pending filter")).click();
  await wait(() => document.querySelectorAll(filters)[2]?.getAttribute("aria-pressed") === "true", "active filter");
  const seen = new Set();
  const observations = [];
  globalThis.takeNoticePaints = () => observations.splice(0);
  function scan() {
    for (const item of document.querySelectorAll(".hyper-notice-list li")) {
      const label = item.querySelector(".hyper-notice-subject")?.textContent.trim();
      if (!label?.startsWith("ledger_check_") || seen.has(label)) continue;
      const button = item.querySelector(".hyper-notice-actions button");
      if (!button) continue;
      const rect = button.getBoundingClientRect();
      const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
      if (!rect.width || button.disabled || !button.contains(hit)) continue;
      seen.add(label);
      observations.push({
        label,
        painted: performance.timeOrigin + performance.now(),
        published: item.querySelector("time").dateTime,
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
  new MutationObserver(schedule).observe(document.querySelector(".hyper-notice-inbox"), {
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
      window.setSize(1080, 760);
      window.show();
      window.focus();
      const facts = await contents.executeJavaScript("(" + observeInbox.toString() + ")()");
      const sandbox = app.getAppMetrics().find((entry) => entry.pid === contents.getOSProcessId())?.sandboxed;
      const bundleFiles = await checkPackagedStudio(studio, bundle);
      await mark("inbox-ready", { ...facts, sandbox, bundleFiles });
      let observed = 0;
      while (!contents.isDestroyed()) {
        const painted = await contents.executeJavaScript("globalThis.takeNoticePaints()");
        for (const row of painted) await mark(row.label, row);
        const before = observed;
        observed += painted.length;
        if (before < 2 && observed >= 2) {
          await fs.writeFile(path.join(root, "pending-approvals.jpg"), (await contents.capturePage()).toJPEG(88));
        }
        await sleep(20);
      }
    })().catch((error) => { if (!contents.isDestroyed()) void mark("inbox-failure", { error: String(error) }); });
  });
});
require(path.join(studio, "dist-desktop/main.cjs"));
