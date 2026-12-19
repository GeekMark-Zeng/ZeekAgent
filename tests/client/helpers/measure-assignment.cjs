const { app, BrowserWindow } = require("electron");
const { mkdir, writeFile } = require("node:fs/promises");
const { join, resolve } = require("node:path");

const root = process.argv[2];
app.setPath("userData", join(root, "profile"));

app.whenReady().then(async () => {
  const window = new BrowserWindow({
    show: false, useContentSize: true,
    webPreferences: { offscreen: true, backgroundThrottling: false,
      sandbox: true, nodeIntegration: false, contextIsolation: true },
  });
  const samples = [];
  const reports = resolve(__dirname, "../../../.dev/studio-client/reports/assignment-layout");
  const capture = process.env.STUDIO_CAPTURE_ASSIGNMENT_LAYOUT === "1";
  if (capture) await mkdir(reports, { recursive: true });
  for (const width of [360, 600, 960]) {
    window.setContentSize(width, 850);
    await window.loadFile(join(root, "page.html"));
    await window.webContents.executeJavaScript(`document.fonts.ready.then(() =>
      new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))`);
    samples.push(await window.webContents.executeJavaScript(`(() => {
      const select = selector => document.querySelector(selector);
      const widthOf = element => element.getBoundingClientRect().width;
      const plan = select(".hyper-plan-panel");
      const reply = plan.closest(".hyper-activity-decisions > article");
      const content = reply;
      const style = getComputedStyle(content);
      const title = plan.querySelector(".hyper-plan-heading").getBoundingClientRect();
      const action = plan.querySelector(".hyper-original-toggle").getBoundingClientRect();
      const elements = [select('[role=log]'), plan, select(".hyper-assignment-link"), select(".hyper-plan-header")];
      return {
        pane: innerWidth,
        available: widthOf(select(".hyper-activity-decisions")),
        bubble: widthOf(reply),
        panel: widthOf(plan),
        innerWidth: content.clientWidth - parseFloat(style.paddingInlineStart) - parseFloat(style.paddingInlineEnd),
        short: widthOf(select('[data-message-id="reply-ack"]')),
        sameHeaderRow: title.bottom > action.top && title.top < action.bottom,
        overflow: Math.max(...elements.map(element => element.scrollWidth - element.clientWidth)),
      };
    })()`));
    if (capture) {
      const screenshot = await window.webContents.capturePage();
      await writeFile(join(reports, `plan-${width}.png`), screenshot.toPNG());
    }
  }
  await writeFile(join(root, "bounds.json"), JSON.stringify(samples));
  if (capture) await writeFile(join(reports, "bounds.json"), JSON.stringify(samples, null, 2));
  app.quit();
}).catch(error => { console.error(error); app.exit(1); });
