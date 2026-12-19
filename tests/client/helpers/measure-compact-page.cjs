const { app, BrowserWindow } = require("electron");
const { writeFile } = require("node:fs/promises");
const { join } = require("node:path");

const root = process.argv[2];
app.setPath("userData", join(root, "profile"));

app.whenReady().then(async () => {
  const window = new BrowserWindow({
    show: false,
    useContentSize: true,
    webPreferences: {
      offscreen: true, backgroundThrottling: false, sandbox: true, nodeIntegration: false, contextIsolation: true,
    },
  });
  const samples = [];
  for (const width of [635, 560]) {
    window.setContentSize(width, 850);
    await window.loadFile(join(root, "page.html"));
    await window.webContents.executeJavaScript(`document.fonts.ready.then(() =>
      new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))`);
    const sample = await window.webContents.executeJavaScript(`({
      width: innerWidth,
      headingFits: (() => {
        const heading = document.querySelector(".hyper-breadcrumb strong");
        return heading.clientWidth >= heading.scrollWidth;
      })(),
      controls: Array.from(document.querySelectorAll("[data-measure]"), control => {
        const { left, right } = control.getBoundingClientRect();
        return { name: control.dataset.measure, left, right };
      }),
    })`);
    samples.push(sample);
  }
  await writeFile(join(root, "bounds.json"), JSON.stringify(samples));
  app.quit();
}).catch(error => {
  console.error(error);
  app.exit(1);
});
