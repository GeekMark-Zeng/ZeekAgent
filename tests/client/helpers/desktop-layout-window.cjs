const { app, BrowserWindow } = require("electron");
const { writeFileSync } = require("node:fs");
const { join } = require("node:path");
const fail = (error) => {
  console.error(error);
  app.exit(1);
};
process.on("uncaughtException", fail);
let phase = "startup";
const timer = setTimeout(() => fail("Waiting for " + phase), 9000);
app.setPath("userData", join(__dirname, "profile"));
app
  .whenReady()
  .then(async () => {
    const measure = require("./measure.cjs");
    const window = new BrowserWindow({
      show: false,
      width: measure.width ?? 560,
      height: 600,
      webPreferences: {
        sandbox: true,
        contextIsolation: true,
        backgroundThrottling: false,
        offscreen: true,
      },
    });
    const web = window.webContents;
    phase = "layout";
    web.on("console-message", (data) => {
      if (data.level === "error") console.error(data.message);
    });
    await window.loadFile(join(__dirname, "view.html"));
    const result = await measure(web, (step) => { phase = step; });
    writeFileSync(join(__dirname, "result.json"), JSON.stringify(result));
    clearTimeout(timer);
    window.destroy();
    app.quit();
  })
  .catch((error) => {
    console.error(error);
    app.exit(1);
  });
