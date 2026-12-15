// Independent assessment of sealed artifacts. Never put this file in the agent's workspace.
import assert from "node:assert/strict";
import { once } from "node:events";
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join, resolve, sep } from "node:path";

const require = createRequire(new URL("../../../src/builtin/browser_sdk/package.json", import.meta.url));
const { chromium } = require("playwright-core");
const [directory, output] = process.argv.slice(2);
assert(directory && output, "Usage: node browser.mjs SEALED_PROJECT NEW_EVIDENCE_FOLDER");
const root = realpathSync(directory);
assert(!existsSync(output), "Do not overwrite a recorded evaluation.");
assert(!resolve(output).toLowerCase().startsWith((root + sep).toLowerCase()), "Keep evidence outside the project.");
mkdirSync(output);
const mime = {
  ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
  ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
};
const server = createServer((req, res) => {
  try {
    const path = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
    if (path === "/favicon.ico") return res.writeHead(204).end();
    const candidate = resolve(root, "." + (path === "/" ? "/index.html" : path));
    assert(candidate.startsWith(root + sep) && !candidate.slice(root.length).includes(":"));
    const file = realpathSync(candidate);
    assert(req.method === "GET" && file.startsWith(root + sep) && Object.hasOwn(mime, extname(file)));
    const bytes = readFileSync(file);
    res.writeHead(200, { "content-type": mime[extname(file)], "cache-control": "no-store" });
    res.end(bytes);
  } catch {
    res.writeHead(404).end();
  }
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = "http://127.0.0.1:" + server.address().port;
const answers = ["RRLL", "DDRRRUULRDDLLLUU", "RURRDDLDLLUU"];
const names = ["Dawn Quay", "North Reach", "Last Light"];
const limits = [8, 20, 12];
const keys = { U: "Up", D: "Down", L: "Left", R: "Right" };
const results = {};
const diagnostics = { external: [], errors: [], layouts: [], touch: false };
let browser;

function fit(page) {
  return page.evaluate(() => {
    const rects = [...document.querySelectorAll("button, [role=img]")].map(el => el.getBoundingClientRect())
      .filter(r => r.width > 0 && r.height > 0);
    return {
      width: document.documentElement.clientWidth,
      scroll: document.documentElement.scrollWidth,
      height: innerHeight,
      actionsVisible: rects.every(r => r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight),
    };
  });
}

async function evaluate(phone) {
  const context = await browser.newContext({
    viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 800 },
    isMobile: phone, hasTouch: phone, deviceScaleFactor: 1, serviceWorkers: "block",
  });
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin === origin || ["data:", "blob:"].includes(url.protocol)) return route.continue();
    diagnostics.external.push(url.protocol);
    return route.abort("blockedbyclient");
  });
  await context.routeWebSocket("**/*", socket => socket.close());
  const page = await context.newPage();
  page.on("pageerror", error => diagnostics.errors.push(error.message.slice(0, 200)));
  await page.addInitScript(() => {
    document.addEventListener("pointerdown", event => {
      if (event.isTrusted && event.pointerType === "touch") window.touchedByJudge = true;
    }, true);
  });
  page.setDefaultTimeout(2800);
  const button = name => {
    const exact = page.getByRole("button", { name, exact: true });
    if (name !== "Pause" && name !== "Resume") return exact;
    return exact.or(page.getByRole("button", { name: name + " voyage", exact: true }));
  };
  let trace;
  const hit = name => {
    trace.push({ action: phone ? "tap" : "click", name });
    return phone ? button(name).tap() : button(name).click();
  };
  const show = name => page.getByText(name, { exact: true }).first().waitFor({ state: "visible" });
  const text = async () => (await page.locator("body").innerText()).replace(/\s+/g, " ").trim();
  const state = async () => {
    const content = await text();
    const number = label => {
      const match = new RegExp(label + "\\s*(\\d+)", "i").exec(content);
      assert(match, "Missing visible " + label);
      return Number(match[1]);
    };
    const tide = /tide\s*(low|high)/i.exec(content);
    assert(tide, "Missing tide");
    const values = [number("Column"), number("Row"), number("Moves"), number("Rescued"), tide[1].toLowerCase()];
    trace.push({ state: values });
    return values;
  };
  const travel = async route => {
    for (const key of route) {
      if (phone) await hit(keys[key]);
      else {
        trace.push({ key: "Arrow" + keys[key] });
        await page.keyboard.press("Arrow" + keys[key]);
      }
    }
  };
  const capture = async label => {
    const tag = (phone ? "phone-" : "desktop-") + label;
    diagnostics.layouts.push({ tag, ...await fit(page) });
    await page.screenshot({ path: join(output, tag + ".png"), animations: "disabled" });
  };
  const checks = async (key, fn) => {
    trace = [];
    try {
      await fn();
      results[key] = { passed: true, trace };
    } catch (error) {
      results[key] = { passed: false, trace, reason: error.message.slice(0, 340) };
      await page.screenshot({ path: join(output, key + "-last.png") }).catch(() => {});
    }
  };
  async function reload() {
    trace.push({ action: "reload" });
    await page.reload();
  }
  async function fresh() {
    trace.push({ action: "reset" });
    await page.evaluate(() => localStorage.clear());
    await page.goto(origin);
    await button("Start Dawn Quay").waitFor({ state: "visible" });
  }
  async function begin() {
    await hit("Start Dawn Quay");
    await show("Dawn Quay");
  }
  async function start() {
    await fresh();
    await begin();
  }
  async function win(index) {
    await travel(answers[index]);
    assert.match(await text(), /Rescue complete/i);
    assert.deepEqual(await state(), [1, index === 2 ? 2 : 1, answers[index].length, index ? 2 : 1,
      index === 1 ? "high" : "low"]);
  }
  async function nextLevel(index) {
    await hit("Next chart");
    await show(names[index]);
    assert.equal((await state())[2], 0);
  }
  async function enter(index) {
    await start();
    for (let n = 0; n < index; n++) {
      await win(n);
      await nextLevel(n + 1);
    }
  }
  await page.goto(origin);
  try {
    if (phone) {
      await checks("F6", async () => {
        await fresh();
        await capture("entry");
        await begin();
        await travel("R");
        diagnostics.touch = await page.evaluate(() => window.touchedByJudge === true);
        assert(diagnostics.touch);
        await capture("play");
        assert.deepEqual(await state(), [2, 1, 1, 0, "high"]);
        await hit("Pause");
        await capture("pause");
        await hit("Resume");
        await hit("Undo");
        assert.deepEqual(await state(), [1, 1, 0, 0, "low"]);
        await win(0);
        await capture("win");
      });
      return;
    }
    await checks("F1", async () => {
      await fresh();
      await capture("entry");
      await begin();
      assert.deepEqual(await state(), [1, 1, 0, 0, "low"]);
      assert.deepEqual(diagnostics.external, []);
    });
    for (let index = 0; index < answers.length; index++) {
      await checks("F" + (2 + index), async () => {
        await enter(index);
        await win(index);
        if (index === 0) await capture("win");
      });
    }
    await checks("F5", async () => {
      await start();
      await travel("DU".repeat(limits[0] / 2));
      assert.match(await text(), /out of moves/i);
      await capture("loss");
      await hit("Retry");
      assert.deepEqual(await state(), [1, 1, 0, 0, "low"]);
      await travel("R");
      assert.equal((await state())[2], 1);
    });
    await checks("X1", async () => {
      await start();
      await travel("LU");
      assert.deepEqual(await state(), [1, 1, 0, 0, "low"]);
      await travel("DR");
      assert.deepEqual(await state(), [1, 2, 1, 0, "high"]);
      await capture("blocked");
      await hit("Undo");
      assert.deepEqual(await state(), [1, 1, 0, 0, "low"]);
    });
    await checks("X2", async () => {
      await start();
      await travel("R");
      assert.deepEqual(await state(), [2, 1, 1, 0, "high"]);
      await enter(1);
      await travel("R");
      assert.deepEqual(await state(), [1, 1, 0, 0, "high"]);
    });
    await checks("X3", async () => {
      await start();
      await travel("RR");
      const picked = await state();
      assert.deepEqual(picked, [3, 1, 2, 1, "low"]);
      await capture("rescue");
      await hit("Undo");
      assert.deepEqual(await state(), [2, 1, 1, 0, "high"]);
      await travel("R");
      assert.deepEqual(await state(), picked);
    });
    await checks("X4", async () => {
      await start();
      await travel("R");
      await capture("play");
      await hit("Pause");
      await capture("pause");
      await travel("RR");
      assert.deepEqual(await state(), [2, 1, 1, 0, "high"]);
      await hit("Resume");
      await travel("R");
      assert.deepEqual(await state(), [3, 1, 2, 1, "low"]);
    });
    await checks("X5", async () => {
      await enter(2);
      await travel(answers[2].slice(0, -1));
      assert.equal((await state())[2], limits[2] - 1);
      await travel(answers[2].slice(-1));
      assert.deepEqual(await state(), [1, 2, limits[2], 2, "low"]);
      assert.match(await text(), /rescue complete/i);
    });
    await checks("R1", async () => {
      await start();
      await travel("RR");
      const before = await state();
      assert.deepEqual(before, [3, 1, 2, 1, "low"]);
      await reload();
      await show("Dawn Quay");
      assert.deepEqual(await state(), before);
      await travel("LL");
      assert.match(await text(), /rescue complete/i);
    });
    await checks("R2", async () => {
      await start();
      await travel("R");
      await hit("Pause");
      await reload();
      await show("Dawn Quay");
      assert.match(await text(), /paused/i);
      await travel("R");
      assert.deepEqual(await state(), [2, 1, 1, 0, "high"]);
      await hit("Resume");
      await travel("R");
      assert.equal((await state())[2], 2);
    });
    await checks("R3", async () => {
      await start();
      await win(0);
      await reload();
      await show("Dawn Quay");
      assert.match(await text(), /wins:\s*1\b/i);
      await hit("Retry");
      await travel("DU" + answers[0]);
      assert.match(await text(), /wins:\s*2\b/i);
      assert.match(await text(), /best\s*4\b/i);
      await reload();
      await show("Dawn Quay");
      assert.match(await text(), /best\s*4\b/i);
      assert.match(await text(), /wins:\s*2\b/i);
      await nextLevel(1);
      await win(1);
      await reload();
      await show("North Reach");
      assert.match(await text(), /best\s*16\b/i);
      await hit("Charts");
      await begin();
      assert.match(await text(), /best\s*4\b/i);
    });
    await checks("R4", async () => {
      await start();
      await travel("R");
      const damaged = await page.evaluate(() => {
        const keys = Object.keys(localStorage);
        for (const key of keys) localStorage.setItem(key, "{unfinished");
        return keys.length;
      });
      assert(damaged > 0, "No web storage to exercise");
      trace.push({ action: "truncate-save", count: damaged });
      await reload();
      // Only the fresh-trip decision on this intentionally damaged test save is in scope.
      const recoveryPrompts = new Set([
        "Start a fresh trip? The unreadable save will be preserved as a backup.",
        "The unreadable save will be replaced. Start a fresh trip?",
      ]);
      const choices = [];
      const chooseFreshTrip = async dialog => {
        const accepted = !choices.length && dialog.type() === "confirm" && recoveryPrompts.has(dialog.message());
        choices.push(accepted);
        trace.push({ action: "confirm-fresh-trip", accepted });
        if (accepted) await dialog.accept();
        else await dialog.dismiss();
      };
      page.on("dialog", chooseFreshTrip);
      try {
        await begin();
      } finally {
        page.off("dialog", chooseFreshTrip);
      }
      assert(choices.every(Boolean), "Unexpected dialog while starting a fresh trip");
      await travel("D");
      assert.deepEqual(await state(), [1, 2, 1, 0, "high"]);
    });
  } finally {
    await context.close();
  }
}

try {
  browser = await chromium.launch({ channel: "msedge", headless: true, chromiumSandbox: true });
  diagnostics.browser = browser.version();
  for (const phone of [false, true]) await evaluate(phone);
  writeFileSync(join(output, "results.json"), JSON.stringify({ results, diagnostics }, null, 2) + "\n");
  const failed = Object.keys(results).filter(key => !results[key].passed);
  console.log(JSON.stringify({ total: Object.keys(results).length, failed, diagnostics }));
  if (failed.length || diagnostics.external.length || diagnostics.errors.length) process.exitCode = 1;
} finally {
  await browser?.close();
  server.close();
}
