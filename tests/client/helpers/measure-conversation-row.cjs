const { app, BrowserWindow } = require("electron");
const { join } = require("node:path");
const { writeFile } = require("node:fs/promises");

const root = process.argv[2];
app.setPath("userData", join(root, "profile"));
app.whenReady().then(async () => {
  const window = new BrowserWindow({
    show: false, useContentSize: true, width: 640, height: 460,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false },
  });
  await window.loadFile(join(root, "page.html"));
  const contents = window.webContents;
  contents.debugger.attach("1.3");
  const mouse = (x, y) => contents.debugger.sendCommand("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
  const measure = () => contents.executeJavaScript(`(() => {
    const selected = document.querySelector(".hyper-session-main[data-active=true]");
    const row = selected.querySelector(".hyper-session-row");
    const trash = selected.querySelector(".hyper-session-delete");
    const box = row.getBoundingClientRect();
    return { x: box.x + 12, y: box.y + box.height / 2, width: box.width, visible: trash.getClientRects().length > 0 };
  })()`);
  await mouse(500, 350);
  const idle = await measure();
  await mouse(idle.x, idle.y);
  const hovered = await measure();
  await mouse(500, 350);
  const left = await measure();
  const { root: doc } = await contents.debugger.sendCommand("DOM.getDocument");
  const { nodeId } = await contents.debugger.sendCommand("DOM.querySelector", {
    nodeId: doc.nodeId, selector: ".hyper-session-row[aria-current=true]",
  });
  await contents.debugger.sendCommand("DOM.enable");
  await contents.debugger.sendCommand("CSS.enable");
  await contents.debugger.sendCommand("CSS.forcePseudoState", { nodeId, forcedPseudoClasses: ["focus-visible"] });
  const focused = await measure();
  await writeFile(join(root, "layout.json"), JSON.stringify({ idle, hovered, left, focused }));
  app.quit();
}).catch(error => { console.error(error); app.exit(1); });
