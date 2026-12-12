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
    const window = new BrowserWindow({
      show: false,
      width: 560,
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
    const snapshot = () =>
      web.executeJavaScript(`(async () => {
    for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
    const area = document.querySelector(".message-scroll");
    const editor = document.querySelector("textarea");
    return {
      top: area.scrollTop, gap: area.scrollHeight - area.scrollTop - area.clientHeight,
      editor: editor.clientHeight, overflow: editor.scrollHeight > editor.clientHeight,
    };
  })()`);
    phase = "focus";
    await web.executeJavaScript("document.querySelector('textarea').focus()");
    phase = "reading";
    const initial = await snapshot();
    await web.insertText("A line of a longer message.\n".repeat(32));
    phase = "edit";
    const grown = await snapshot();
    phase = "next character";
    await web.insertText("One more sentence.");
    phase = "settle edit";
    const edited = await snapshot();
    await web.executeJavaScript(
      "document.querySelector('.message-scroll').scrollTop = 240",
    );
    phase = "scroll";
    const reading = await snapshot();
    await web.insertText(" Keep reading.");
    phase = "continue";
    const continued = await snapshot();
    writeFileSync(
      join(__dirname, "result.json"),
      JSON.stringify({ initial, grown, edited, reading, continued }),
    );
    clearTimeout(timer);
    window.destroy();
    app.quit();
  })
  .catch((error) => {
    console.error(error);
    app.exit(1);
  });
