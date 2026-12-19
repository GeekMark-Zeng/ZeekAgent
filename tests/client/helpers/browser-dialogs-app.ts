import { app, BaseWindow, WebContentsView, dialog } from "electron";
import { createRequire } from "node:module";
import { join } from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import assert from "node:assert/strict";

const [root, sdk] = process.argv.slice(2);
app.setPath("userData", join(root, "profile"));
const requireSdk = createRequire(join(sdk, "package.json"));
const { chromium } = requireSdk("playwright-core");
const { connect } = requireSdk("./electron.cjs");
const { runScenario } = requireSdk("./scenario-runner.cjs");
void app
  .whenReady()
  .then(async () => {
    const window = new BaseWindow({ show: true, width: 600, height: 400 });
    const view = new WebContentsView({
      webPreferences: { sandbox: true, nodeIntegration: false },
    });
    window.contentView.addChildView(view);
    view.setBounds({ x: 0, y: 0, width: 600, height: 400 });
    let nativeDialogs = 0;
    // Test sentinel only: production must never call the native dialog API for this owned page.
    dialog.showMessageBox = (async () => {
      nativeDialogs++;
      return { response: 1, checkboxChecked: false };
    }) as typeof dialog.showMessageBox;
    const original = view.webContents.listeners("-run-dialog")[0];
    const connection = await connect({ chromium, contents: view.webContents });
    const page = connection.page;
    page.once("dialog", (item: any) => {
      void item.accept();
    });
    const confirmAccept = await page.evaluate(() =>
      confirm("Delete a record?"),
    );
    page.once("dialog", (item: any) => {
      void item.dismiss();
    });
    const confirmCancel = await page.evaluate(() => confirm("Keep a record?"));
    assert.equal(nativeDialogs, 0, "Owned verification opened a native dialog");
    await page.route("https://preview.zeek.invalid/**", (route: any) =>
      route.fulfill({
        contentType: "text/html",
        body:
          '<button id="remove" onclick="window.removed=confirm(\'Delete?\')">Delete</button>' +
          '<input id="restore" type="file" hidden onchange="window.uploadDone=this.files[0].text().then(t=>window.uploaded=JSON.parse(t))">' +
          '<input id="other" type="file" hidden><input id="visible" type="file">' +
          '<button id="choose" onclick="restore.click()">Choose file</button>',
      }),
    );
    let sequence = 0;
    let fileChooserKeptWindowEnabled = true;
    const run = async (calls: unknown[]) => {
      const output = join(root, "scenario-" + sequence++);
      await mkdir(output);
      return runScenario({
        page,
        scenario: { entry_path: "index.html", calls },
        output,
        checkpoint: async (kind: string, value: any) => {
          if (
            kind === "step" &&
            value.step.tool === "browser_click" &&
            calls.some((call: any) => call.arguments?.target === "#choose")
          ) {
            fileChooserKeptWindowEnabled &&= window.isEnabled();
          }
        },
        upload: async (action: (file: unknown) => Promise<void>) => {
          await action({
            name: "fixture.json",
            mimeType: "application/json",
            buffer: Buffer.from('{"value":7}'),
          });
          return { selected: true };
        },
      });
    };
    const expectDialog = (accept: boolean, message = "Delete?") => ({
      tool: "browser_expect_dialog",
      arguments: { type: "confirm", message, accept },
    });
    const click = { tool: "browser_click", arguments: { target: "#remove" } };
    const check = (value: boolean) => ({
      tool: "browser_verify_expression",
      arguments: { function: `() => window.removed === ${value}` },
    });
    const scenario = await run([
      expectDialog(false),
      click,
      check(false),
      expectDialog(true),
      click,
      check(true),
    ]);
    const unexpected = await run([click]);
    const unconsumed = await run([expectDialog(true)]);
    const mismatch = await run([expectDialog(true, "Another record?"), click]);
    const fileSelection = await run([
      { tool: "browser_click", arguments: { target: "#choose" } },
      {
        tool: "browser_upload",
        arguments: { target: "#restore", download_step: 0 },
      },
      {
        tool: "browser_verify_expression",
        arguments: {
          function:
            "async () => { await window.uploadDone; return window.uploaded.value === 7; }",
        },
      },
    ]);
    const fileChooserListenersRestored =
      page.listenerCount("filechooser") === 0;
    const orphanUpload = await run([
      {
        tool: "browser_upload",
        arguments: { target: "#restore", download_step: 0 },
      },
    ]);
    const mismatchedUpload = await run([
      { tool: "browser_click", arguments: { target: "#choose" } },
      {
        tool: "browser_upload",
        arguments: { target: "#other", download_step: 0 },
      },
    ]);
    const scriptedUpload = await run([
      {
        tool: "browser_evaluate",
        arguments: {
          function: "() => document.querySelector('#restore').click()",
        },
      },
      {
        tool: "browser_upload",
        arguments: { target: "#restore", download_step: 0 },
      },
    ]);
    const visibleUpload = await run([
      {
        tool: "browser_upload",
        arguments: { target: "#visible", download_step: 0 },
      },
    ]);
    let opened!: () => void;
    const opening = new Promise<void>((resolve) => {
      opened = resolve;
    });
    page.once("dialog", () => opened());
    const pending = page
      .evaluate(() => {
        (window as any).cancelled = confirm("Pending");
      })
      .catch(() => {});
    await opening;
    await connection.close();
    await pending;
    const pendingCancelled =
      await view.webContents.executeJavaScript("window.cancelled");
    const defaultRestored = view.webContents
      .listeners("-run-dialog")
      .includes(original);
    await writeFile(
      join(root, "result.json"),
      JSON.stringify({
        confirmAccept,
        confirmCancel,
        nativeDialogs,
        pendingCancelled,
        defaultRestored,
        scenario,
        unexpected,
        unconsumed,
        mismatch,
        fileSelection,
        fileChooserKeptWindowEnabled,
        fileChooserListenersRestored,
        orphanUpload,
        mismatchedUpload,
        scriptedUpload,
        visibleUpload,
      }),
    );
    view.webContents.close({ waitForBeforeUnload: false });
    window.destroy();
    app.exit(0);
  })
  .catch(async (error) => {
    await writeFile(join(root, "error.txt"), error.stack || String(error));
    app.exit(1);
  });
