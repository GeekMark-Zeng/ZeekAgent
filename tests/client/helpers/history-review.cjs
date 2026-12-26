// Exercise the production host, protocol, preload and renderer without taking the desktop focus.
const { app, BaseWindow, dialog, screen } = require("electron");
const assert = require("node:assert/strict");
const { readFileSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");

const root = process.env.STUDIO_PROFILE_DIR;
const studio = process.env.ZEEK_HISTORY_BUILD;
const kind = process.env.ZEEK_HISTORY_SAMPLE;
assert(["managed", "note"].includes(kind));
assert(path.isAbsolute(root) && path.isAbsolute(studio) && path.basename(root) === "inspection-" + kind);
const connection = JSON.parse(readFileSync(path.join(root, "connection.json"), "utf8"));
assert.equal(connection.mode, "external");
assert.match(connection.endpoint, /^http:\/\/127\.0\.0\.1:\d+$/);

const requests = [];
const invoke = http.request;
http.request = function (...args) {
  const url = args[0];
  assert(url instanceof URL);
  assert.equal(url.origin, connection.endpoint);
  const request = invoke.apply(this, args);
  const row = { path: url.pathname.replace(/\b[a-z]+_[0-9a-f]{32}\b/g, ":id"), method: request.method };
  requests.push(row);
  request.once("response", (response) => {
    row.status = response.statusCode;
  });
  return request;
};
function left() {
  return Math.min(...screen.getAllDisplays().map((target) => target.bounds.x)) - 2600;
}
BaseWindow.prototype.show = function () {
  this.setSkipTaskbar(true);
  this.setFocusable(false);
  this.setPosition(left(), 0, false);
  this.showInactive();
};
dialog.showErrorBox = (_title, message) => {
  console.error(message);
  process.exitCode = 1;
};

async function exercise(contents) {
  const owner = BaseWindow.getAllWindows().find((win) => win.studioContents === contents);
  assert(owner);
  owner.setBounds({ x: left(), y: 0, width: 1260, height: 850 });
  contents.setBackgroundThrottling(false);
  const evaluate = (expression) => contents.executeJavaScript(expression);
  const waitFor = async (expression, label) => {
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
      const value = await evaluate(expression);
      if (value) return value;
      await sleep(50);
    }
    throw Error("Missing " + label);
  };
  const find = (selector) => "document.querySelector(" + JSON.stringify(selector) + ")";
  const ready = (selector) => waitFor("!!" + find(selector), selector);
  const checkSessionSettings = async () => {
    const fields = await evaluate(
      "[...document.querySelectorAll('.history-session-settings dd')].map(el => el.innerText.trim() && el.dataset.tooltip)",
    );
    assert.equal(fields.length, 2);
    assert(["workspace_readonly", "workspace_full", "full"].includes(fields[0]));
    assert(["trusted_local", "isolated"].includes(fields[1]));
  };
  const click = async (selector) => {
    const position = await waitFor(
      `(() => {
      const el = ${find(selector)};
      if (!el) return;
      el.scrollIntoView({block:'nearest'});
      const r = el.getBoundingClientRect();
      const x = Math.round(r.x + r.width / 2), y = Math.round(r.y + r.height / 2);
      return el.contains(document.elementFromPoint(x, y)) && {x, y};
    })()`,
      selector,
    );
    contents.sendInputEvent({ type: "mouseMove", ...position });
    for (const type of ["mouseDown", "mouseUp"])
      contents.sendInputEvent({ type, button: "left", clickCount: 1, ...position });
  };
  const capture = async (name) => {
    await evaluate("document.fonts.ready.then(() => null)");
    await sleep(300);
    assert.equal(
      await evaluate(`!!document.querySelector(
      'textarea, .composer, .checkpoint-recovery, .message-content a, .message-content img, [role=alert]'
    )`),
      false,
    );
    assert.equal(await evaluate("document.body.scrollWidth <= innerWidth"), true);
    const image = await contents.capturePage();
    assert(!image.isEmpty());
    writeFileSync(path.join(root, name + ".png"), image.toPNG());
  };

  await ready(".history-review .history-mode");
  assert.equal(await evaluate("typeof require + ':' + typeof process"), "undefined:undefined");
  assert.equal(app.getAppMetrics().find((p) => p.pid === contents.getOSProcessId())?.sandboxed, true);
  contents.focus();
  await ready(".history-transcript .message");
  await checkSessionSettings();
  assert(!requests.some((row) => row.path === "/api/v1/hyperagent"));
  await capture("session");
  if (kind === "note") {
    await waitFor(
      "document.querySelector('.history-transcript').innerText.includes('Keep the note?')",
      "the frozen question",
    );
    await click(".history-tabs button:nth-child(2)");
    await ready(".checkpoint-entry");
    await capture("checkpoints");
    await click(".history-tabs button:nth-child(3)");
    await waitFor(
      "[...document.querySelectorAll('.change-text-rows')].some(e => e.textContent.includes('First committed attachment.'))",
      "the recorded text diff",
    );
    await capture("changes");
    await click(".rail > .rail-link:nth-child(3)");
    await ready(".history-overview code");
    await click(".history-overview .history-row");
    await ready(".history-transcript .message");
  } else {
    await click(".rail > .rail-link:first-child");
    await waitFor(
      "document.querySelector('.history-coordinator [data-tooltip=read_only_review]')?.innerText.trim()",
      "the saved coordinator status",
    );
    assert(requests.some((row) => row.path === "/api/v1/hyperagent" && row.method === "GET"));
    await ready(".history-hyper .message");
    await ready(".history-goals .history-trigger");
    if (!(await evaluate("!!document.querySelector('.history-goals [aria-expanded=true]')")))
      await click(".history-goals .history-trigger");
    await ready(".history-item .history-trigger");
    await capture("hyperagent");
    await click(".history-item .history-trigger");
    await ready(".history-item .button");
    await capture("work-item");
    await click(".history-item .button");
    await ready(".history-back");
    await ready(".history-transcript .message");
    await ready(".history-transcript .dispatch-details-link");
    assert.equal(
      await evaluate("document.querySelector('.history-transcript').innerText.includes('Original outcomes')"),
      false,
    );
  }
  owner.setBounds({ x: left(), y: 0, width: 560, height: 650 });
  await capture("narrow");
  await checkSessionSettings();
  await click(".topbar .button");
  await ready(".service-connection");
  assert(requests.length >= 5);
  assert(requests.every((row) => row.status === 200 && row.method === "GET"));
  assert(!requests.some((row) => /\/(?:events|providers|credentials|service|artifacts|file-events)\b/.test(row.path)));
}

app.on("web-contents-created", (_event, contents) => {
  contents.on("did-finish-load", () => {
    if (!contents.getURL().startsWith("studio://app/")) return;
    void exercise(contents)
      .then(
        () => ({ ok: true }),
        async (error) => {
          const image = await contents.capturePage().catch(() => null);
          if (image) writeFileSync(path.join(root, "failure.png"), image.toPNG());
          return { ok: false, problem: String(error) };
        },
      )
      .then((result) => {
        writeFileSync(path.join(root, "audit.json"), JSON.stringify({ ...result, requests }));
        app.quit();
      });
  });
});
require(path.join(studio, "dist-desktop/main.cjs"));
