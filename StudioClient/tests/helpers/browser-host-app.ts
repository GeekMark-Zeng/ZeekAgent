import { app, BaseWindow, webContents, WebContentsView } from "electron";
import { existsSync } from "node:fs";
import { once } from "node:events";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { queryObjects } from "node:v8";
import { BrowserHost } from "../../desktop/browser/host";
import { CoreClient } from "../../desktop/transport/http";

const [root, sdk, secret] = process.argv.slice(2);
app.setPath("userData", join(root, "profile"));
process.on("uncaughtException", async (error) => {
  await writeFile(join(root, "app-error.txt"), error.stack || String(error));
  app.exit(1);
});
void app
  .whenReady()
  .then(async () => {
    const window = new BaseWindow({
      width: 1000,
      height: 800,
      show: !process.argv.includes("--background-replay"),
    });
    const studio = new WebContentsView({
      webPreferences: { sandbox: true, nodeIntegration: false },
    });
    window.contentView.addChildView(studio);
    studio.setBounds({ x: 0, y: 0, width: 1000, height: 800 });
    await studio.webContents.loadURL(
      "data:text/html,<h1>Browser host integration</h1>",
    );
    const owner = Object.assign(window, {
      studioContents: studio.webContents,
      studioView: studio,
    });
    const host = new BrowserHost(owner as never, sdk, join(root, "scratch"));
    let openedPages = 0;
    class VerificationPageOwner {}
    if (process.argv.includes("--observe-resources")) {
      let interrupted = false;
      app.on("web-contents-created", (_event, page) => {
        openedPages++;
        Object.defineProperty(page, Symbol("verification-page-owner"), { value: new VerificationPageOwner() });
        page.once("did-start-loading", () => {
          if (!interrupted && existsSync(join(root, "interrupt-first-load"))) {
            interrupted = true;
            setImmediate(() => {
              if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
            });
          }
        });
      });
    }
    const port = JSON.parse(
      await readFile(join(root, "endpoint.json"), "utf8"),
    );
    await host.attach(new CoreClient(`http://127.0.0.1:${port}`), secret);
    let shown = false;
    let inspecting = false;
    let inspectionEnded = false;
    let ownershipChecked = false;
    let previousExecution = "";
    let retiredExecution = "";
    const ticker = setInterval(async () => {
      const active = host.state().executions[0];
      if (active && active.id !== previousExecution) {
        retiredExecution = previousExecution;
        previousExecution = active.id;
      }
      if (active && !ownershipChecked) {
        ownershipChecked = true;
        let rejected = false;
        try {
          host.display("different-session", active.id, {
            x: 0,
            y: 0,
            width: 100,
            height: 100,
          });
        } catch {
          rejected = true;
        }
        if (!rejected) throw new Error("Cross-session preview was admitted.");
      }
      if (active?.step === "browser_evaluate" && !inspecting) {
        const [width, height] = window.getContentSize();
        host.display(active.session_id, active.id, {
          x: 10,
          y: 40,
          width: width - 20,
          height: height - 50,
        });
        if (!retiredExecution)
          throw new Error("No prior execution was observed.");
        // A late cleanup from an ended tab must not hide the current page.
        host.display(active.session_id, retiredExecution);
        host.control(active.session_id, active.id, false);
        inspecting = true;
      }
      if (active?.control === "manual" && !inspectionEnded) {
        inspectionEnded = true;
        if (process.argv.includes("--check-preview-lifecycle")) {
          const page = webContents.getAllWebContents().find(item => item.getURL() === active.url);
          const clip = window.contentView.children.find(member =>
            member.children.some(child => child instanceof WebContentsView && child.webContents === page));
          if (!page || !clip) throw new Error("The inspected workspace page was not found.");
          const bounds = clip.getBounds();
          const displayed = () =>
            window.contentView.children.indexOf(clip) > window.contentView.children.indexOf(studio);
          const original = page.id;
          window.focus();
          page.focus();
          const focused = page.isFocused();
          host.display(active.session_id, active.id);
          const hidden = !displayed();
          const returnedFocus = studio.webContents.isFocused();
          host.display(active.session_id, active.id, bounds);
          const restored = displayed() && !page.isDestroyed() && page.id === original;
          const loaded = once(studio.webContents, "did-finish-load");
          studio.webContents.reload();
          await loaded;
          const hiddenOnReload = !displayed();
          host.display(active.session_id, active.id, bounds);
          const manual = host.state().executions.find(item => item.id === active.id)?.control === "manual";
          await writeFile(join(root, "manual-preview.json"), JSON.stringify({
            focused, hidden, returnedFocus, restored, hiddenOnReload, manual, pagePreserved: !page.isDestroyed(),
          }));
        }
        host.control(active.session_id, active.id, true);
      }
      if (active && !shown) {
        // The first scenario starts hidden; the second shows the very same owned page.
        const [width, height] = window.getContentSize();
        if (active.step === "browser_reload") {
          host.display(active.session_id, active.id, {
            x: 10,
            y: 40,
            width: width - 20,
            height: height - 50,
          });
          shown = true;
        }
      }
      const complete = await readFile(join(root, "result.json")).then(
        () => true,
        () => false,
      );
      const failed = await readFile(join(root, "error.txt")).then(
        () => true,
        () => false,
      );
      if (!complete && !failed) return;
      clearInterval(ticker);
      if (process.argv.includes("--observe-resources")) {
        const extraPages = () => webContents.getAllWebContents().filter(page => page !== studio.webContents).length;
        // Closing a native contents may deliver its destroyed event on the next turn.
        const deadline = Date.now() + 1500;
        while (extraPages() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 20));
        const state = host.state();
        // A terminal receipt may precede the release of the owned scratch directory.
        while ((await readdir(join(root, "scratch"))).length && Date.now() < deadline) {
          await new Promise(resolve => setTimeout(resolve, 20));
        }
        let retainedOwners = queryObjects(VerificationPageOwner);
        while (retainedOwners && Date.now() < deadline) {
          await new Promise(resolve => setTimeout(resolve, 40));
          retainedOwners = queryObjects(VerificationPageOwner);
        }
        await writeFile(join(root, "before-shutdown.json"), JSON.stringify({
          available: state.available, error: state.error, executions: state.executions.length,
          extraPages: extraPages(), openedPages, retainedOwners,
        }));
      }
      await host.shutdown();
      const remaining = host.state().executions.length;
      const studioAlive = !studio.webContents.isDestroyed();
      await writeFile(
        join(root, "cleanup.json"),
        JSON.stringify({ remaining, studioAlive }),
      );
      studio.webContents.close();
      window.destroy();
      app.exit(failed ? 1 : 0);
    }, 25);
  })
  .catch(async (error) => {
    await writeFile(join(root, "app-error.txt"), error.stack || String(error));
    app.exit(1);
  });
