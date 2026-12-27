import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import {
  mkdtemp,
  mkdir,
  readFile,
  writeFile,
  readdir,
  rm,
} from "node:fs/promises";
import { join, resolve, sep } from "node:path";
import { randomBytes } from "node:crypto";
import { createServer } from "node:net";
import { createSocket } from "node:dgram";
import { build } from "esbuild";
import { PNG } from "pngjs";
import { it, expect } from "vitest";

function scenarioServer() {
  const log = execFileSync("cargo", [
    "test", "--locked", "--offline", "-p", "zeekagent-api", "--test", "browser_electron",
    "--no-run", "--message-format=json-render-diagnostics",
  ], { encoding: "utf8", maxBuffer: 24 * 1024 * 1024, windowsHide: true });
  const files = log.trim().split(/\r?\n/).map(line => JSON.parse(line))
    .filter(row => row.target?.name === "browser_electron" && row.executable && row.profile?.test);
  if (files.length !== 1) throw new Error("Expected a unique browser integration test binary.");
  return files[0].executable as string;
}

// Cold compilation is setup work. Keep it outside the host's live input deadline.
const scenarioBinary = process.env.STUDIO_LIVE_RUNTIME === "1" ? scenarioServer() : undefined;
it.runIf(scenarioBinary)(
  "native HTTP pairing runs Chromium input, persistence and isolation through the desktop host",
  async () => {
    const temporary = resolve(".dev/studio-client/tmp/browser-host-live");
    await mkdir(temporary, { recursive: true });
    const root = await mkdtemp(join(temporary, "run-"));
    if (!root.startsWith(temporary + sep))
      throw new Error("Test directory escaped its owner.");
    const sdk = resolve("resources/browser_sdk");
    const secret = randomBytes(32).toString("hex");
    let browser: ChildProcess | undefined;
    let service: ChildProcess | undefined;
    let networkAccesses = 0;
    const tcp = createServer((socket) => {
      networkAccesses++;
      socket.destroy();
    });
    const udp = createSocket("udp4");
    udp.on("message", () => networkAccesses++);
    try {
      await new Promise<void>((resolve) => tcp.listen(0, "127.0.0.1", resolve));
      await new Promise<void>((resolve) => udp.bind(0, "127.0.0.1", resolve));
      const tcpPort = (tcp.address() as { port: number }).port;
      const udpPort = udp.address().port;
      await mkdir(join(root, "snapshot"));
      await writeFile(
        join(root, "snapshot/index.html"),
        `<button id="start">Start</button><canvas></canvas>
<div style="position:fixed;top:0;right:0;width:20px;height:20px;background:#196c91"></div>
<button id="corner" style="position:fixed;right:0;bottom:0" onclick="this.textContent='Corner clicked'">Corner</button>
<button id="export" onclick="exportData()">Export</button>
<input id="restore" type="file" onchange="importLedger(this)">
<script>window.keys=[];window.paintedFrames=0;start.onclick=()=>{localStorage.saved="yes";start.textContent="Playing"};
const sampleLedger={items:[{id:'tea',stock:7}],total:0.3};
if(localStorage.getItem('ledger')===null)localStorage.setItem('ledger',JSON.stringify(sampleLedger));
function importLedger(input){window.importDone=input.files[0].text().then(text=>{
const next=JSON.parse(text);if(typeof next.items[0].stock!=='number'){window.rejected=true;return}
window.restored=next;localStorage.setItem('ledger',JSON.stringify(next))})}
function exportData(){const a=document.createElement('a');a.href=URL.createObjectURL(
new Blob([localStorage.getItem('ledger')],{type:'application/json'}));
a.download='stock.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
onkeydown=e=>keys.push([e.type,e.isTrusted]);onkeyup=e=>keys.push([e.type,e.isTrusted]);
function tick(){window.paintedFrames++;requestAnimationFrame(tick)}tick();</script>`,
      );
      await writeFile(
        join(root, "snapshot/worker.js"),
        "onmessage=()=>postMessage(42)",
      );
      await writeFile(join(root, "snapshot/frame.html"), "<p>Owned frame</p>");
      await writeFile(
        join(root, "snapshot/cancel.html"),
        "<button>Never click after cancellation</button>",
      );
      const check = (code: string) => ({
        tool: "browser_verify_expression",
        arguments: { function: code },
      });
      const entry = {
        engine: "chromium",
        entry_path: "index.html",
        input_paths: ["index.html", "worker.js", "frame.html"],
      };
      await writeFile(
        join(root, "scenarios.json"),
        JSON.stringify([
          {
            ...entry,
            calls: [
              { tool: "browser_click", arguments: { target: "#start" } },
              {
                tool: "browser_press_key",
                arguments: { key: "ArrowRight", hold_ms: 200 },
              },
              check(
                '() => keys.length===2 && keys.every(e=>e[1]) && start.textContent==="Playing"',
              ),
              check(
                '() => typeof require==="undefined" && typeof process==="undefined"',
              ),
              {
                tool: "browser_resize",
                arguments: { width: 390, height: 844 },
              },
              check("() => innerWidth===390 && innerHeight===844"),
              check(
                `async()=>{
                  const before=window.paintedFrames;
                  await new Promise(r=>setTimeout(r,200));
                  if (!(window.paintedFrames > before)) {
                    throw Error(JSON.stringify({before, after:window.paintedFrames, visibility:document.visibilityState}));
                  }
                  return true;
                }`,
              ),
              { tool: "browser_reload", arguments: {} },
              check('() => localStorage.saved==="yes"'),
              {
                tool: "browser_verify_expression",
                arguments: {
                  function:
                    "() => ({width:innerWidth,height:innerHeight,ratio:devicePixelRatio})",
                  expected: { width: 390, height: 844, ratio: 1 },
                },
              },
              { tool: "browser_click", arguments: { target: "#corner" } },
              check('() => corner.textContent==="Corner clicked"'),
              check(`async()=>{
                const worker = new Worker('worker.js');
                const result = await new Promise(r=>{worker.onmessage=e=>r(e.data);worker.postMessage(1)});
                worker.terminate();
                const frame=document.createElement('iframe');frame.src='frame.html';
                const loaded=new Promise(r=>frame.onload=r);document.body.append(frame);await loaded;
                return result===42 && frame.contentDocument.body.textContent.includes('Owned frame');
              }`),
              check(`async()=>{
                const urls=['http://127.0.0.1:${tcpPort}/blocked','https://127.0.0.1:${tcpPort}/blocked',
                  'file:///C:/Windows/win.ini','https://external.zeek.invalid/blocked'];
                const results=await Promise.all(urls.map(url=>fetch(url).then(()=>false,()=>true)));
                const socketDenied=await new Promise(r=>{
                  const w=new WebSocket('ws://127.0.0.1:${tcpPort}/blocked');w.onerror=()=>r(true);w.onclose=()=>r(true);
                  w.onopen=()=>{w.close();r(false)};
                });
                const rtc=new RTCPeerConnection({iceServers:[
                  {urls:'stun:127.0.0.1:${udpPort}'},
                  {urls:'turn:127.0.0.1:${tcpPort}?transport=tcp',username:'test',credential:'test'},
                ]});rtc.createDataChannel('test');await rtc.setLocalDescription(await rtc.createOffer());
                await new Promise(r=>setTimeout(r,700));rtc.close();
                return results.every(Boolean) && socketDenied && window.open('about:blank')===null;
              }`),
              {
                tool: "browser_take_screenshot",
                arguments: { type: "png", filename: "page.png" },
              },
            ],
          },
          { ...entry, calls: [
            check("() => localStorage.saved===undefined"),
            { tool: "browser_take_screenshot", arguments: { type: "png", filename: "background.png" } },
          ] },
          {
            ...entry,
            calls: [
              {
                tool: "browser_evaluate",
                arguments: {
                  function:
                    "async()=>{await new Promise(r=>setTimeout(r,250));return 1}",
                },
              },
              check(
                "() => { throw new Error('Automatic actions must not run after takeover'); }",
              ),
            ],
          },
          {
            engine: "chromium",
            entry_path: "cancel.html",
            input_paths: ["cancel.html"],
            calls: [
              {
                tool: "browser_evaluate",
                arguments: {
                  function:
                    "async()=>{await new Promise(r=>setTimeout(r,5000));return 1}",
                },
              },
              { tool: "browser_click", arguments: { target: "button" } },
            ],
          },
          ...["file", "http"].map((mode) => ({
            ...entry,
            entry_mode: mode,
            calls: [
              check(
                `() => location.protocol === '${mode}:' && start.textContent === 'Start'`,
              ),
              { tool: "browser_click", arguments: { target: "#start" } },
              { tool: "browser_reload", arguments: {} },
              check("() => localStorage.saved === 'yes'"),
              check(`async () => {
                const paths = ['file:///C:/Windows/win.ini', 'http://127.0.0.1:${tcpPort}/blocked',
                  'https://external.zeek.invalid/blocked'];
                const results = await Promise.all(paths.map(p=>fetch(p).then(()=>false,()=>true)));
                const missing = await fetch('./undeclared.txt').then(r=>r.status===404,()=>true);
                return results.every(Boolean) && missing;
              }`),
            ],
          })),
          ...["preview", "file", "http"].map((mode) => ({
            ...entry,
            entry_mode: mode,
            calls: [
              { tool: "browser_download", arguments: { target: "#export" } },
              {
                tool: "browser_upload",
                arguments: { target: "#restore", download_step: 0 },
              },
              check(
                "() => window.restored.items[0].stock === 7 && window.restored.total === 0.3",
              ),
              {
                tool: "browser_upload",
                arguments: {
                  target: "#restore",
                  download_step: 0,
                  fixture: {
                    kind: "replace",
                    path: ["items", 0, "stock"],
                    value: "bad",
                  },
                },
              },
              check(
                "async () => { await window.importDone; return window.rejected && JSON.parse(localStorage.ledger).items[0].stock === 7; }",
              ),
              {
                tool: "browser_corrupt_saved_json",
                arguments: { key: "ledger", download_step: 0 },
              },
              { tool: "browser_reload", arguments: {} },
              {
                tool: "browser_verify_saved_json",
                arguments: { key: "ledger", state: "protected" },
              },
              {
                tool: "browser_upload",
                arguments: { target: "#restore", download_step: 0 },
              },
              check(
                "async () => { await window.importDone; return window.restored.items[0].id === 'tea'; }",
              ),
              {
                tool: "browser_verify_saved_json",
                arguments: { key: "ledger", state: "restored" },
              },
              { tool: "browser_reload", arguments: {} },
              {
                tool: "browser_verify_saved_json",
                arguments: { key: "ledger", state: "restored" },
              },
            ],
          })),
        ]),
      );
      const app = join(root, "app.cjs");
      await build({
        entryPoints: [resolve("tests/client/helpers/browser-host-app.ts")],
        bundle: true,
        platform: "node",
        format: "cjs",
        external: ["electron"],
        outfile: app,
      });
      service = spawn(
        scenarioBinary!,
        ["--exact", "desktop_scenarios::paired_host", "--ignored", "--nocapture"],
        { windowsHide: true, stdio: ["pipe", "ignore", "pipe"],
          env: { ...process.env, ZEEK_DESKTOP_SCENARIOS: root } },
      );
      service.stdin?.end(secret, "ascii");
      let errors = "";
      service.stderr?.on("data", (chunk) => {
        errors = (errors + chunk).slice(-10000);
      });
      for (let attempt = 0; attempt < 100; attempt++) {
        if (
          await readFile(join(root, "endpoint.json")).then(
            () => true,
            () => false,
          )
        )
          break;
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      browser = spawn(
        resolve("node_modules/electron/dist/electron.exe"),
        [app, root, sdk, "--check-preview-lifecycle"],
        { windowsHide: true, env, stdio: ["pipe", "ignore", "pipe"] },
      );
      browser.stdin?.end(secret, "ascii");
      browser.stderr?.on("data", (chunk) => {
        errors = (errors + chunk).slice(-10000);
      });
      const timeout = setTimeout(() => browser?.kill(), 45000);
      const [code] = await once(browser, "exit");
      clearTimeout(timeout);
      const appError = await readFile(
        join(root, "app-error.txt"),
        "utf8",
      ).catch(() => "");
      const serviceError = await readFile(
        join(root, "error.txt"),
        "utf8",
      ).catch(() => "");
      const checkpoint = await readFile(
        join(root, "stderr.jsonl"),
        "utf8",
      ).catch(() => "");
      expect(
        code,
        appError || serviceError + checkpoint.slice(-1600) || errors,
      ).toBe(0);
      const reports = JSON.parse(
        await readFile(join(root, "result.json"), "utf8"),
      );
      expect(
        reports
          .slice(0, 3)
          .map((report: { assertions: number }) => report.assertions),
        JSON.stringify(
          reports[0].steps.filter(
            (step: { status: string }) => step.status !== "success",
          ),
        ),
      ).toEqual([9, 1, 0]);
      expect(networkAccesses).toBe(0);
      expect(JSON.parse(await readFile(join(root, "manual-preview.json"), "utf8"))).toEqual({
        owner: { session: "test-session", run: "test-run", generation: 3 },
        focused: true, hidden: true, returnedFocus: true, restored: true,
        hiddenOnReload: true, manual: true, pagePreserved: true,
        stayedInOtherWindow: true, returnedAfterActivation: true, keptRedisplayedPage: true,
        outsideHidden: true,
        placement: {
          clip: { x: 43, y: 53, width: 360, height: 240 },
          source: { x: -90, y: -75, width: 1280, height: 720 },
          shield: { x: 0, y: 0, width: 360, height: 240 },
          originalViewport: true,
        },
      });
      expect(reports[2].security.manual_intervention).toBe(true);
      expect(reports[2].error).toContain("fresh automatic verification");
      expect(reports[2].steps).toHaveLength(2);
      expect(reports[3]).toMatchObject({ _cancelled: true });
      expect(reports[3].reason).toContain("reconciliation");
      expect(
        reports
          .slice(4, 6)
          .map((report: { assertions: number }) => report.assertions),
      ).toEqual([3, 3]);
      expect(
        reports
          .slice(4, 6)
          .every((report: { steps: { status: string }[] }) =>
            report.steps.every((step) => step.status === "success"),
          ),
        JSON.stringify(reports.slice(4, 6)),
      ).toBe(true);
      for (const report of reports.slice(6)) {
        const downloaded = report.steps[1];
        expect(downloaded.status, JSON.stringify(downloaded)).toBe("success");
        const metadata = JSON.parse(downloaded.text);
        expect(metadata).toMatchObject({
          suggested_filename: "stock.json",
          media_type: "application/json",
        });
        const download = downloaded.artifacts.find(
          (file: { filename: string }) => file.filename.startsWith("download-"),
        );
        const downloadBytes = await readFile(join(root, download.artifact_id));
        expect(JSON.parse(downloadBytes.toString())).toEqual({
          items: [{ id: "tea", stock: 7 }],
          total: 0.3,
        });
        expect(metadata.bytes).toBe(downloadBytes.length);
        expect(report.steps.at(-1).status, JSON.stringify(report.steps)).toBe(
          "success",
        );
      }
      const image = reports[0].steps
        .flatMap(
          (step: { artifacts: { filename: string }[] }) => step.artifacts,
        )
        .find((file: { filename: string }) =>
          file.filename.endsWith("page.png"),
        );
      const png = await readFile(join(root, image.artifact_id));
      expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([390, 844]);
      const background = reports[1].steps.flatMap((step: { artifacts: { filename: string }[] }) => step.artifacts)
        .find((file: { filename: string }) => file.filename.endsWith("background.png"));
      const capture = PNG.sync.read(await readFile(join(root, background.artifact_id)));
      expect([capture.width, capture.height]).toEqual([1280, 720]);
      const marker = 4 * (capture.width * 5 + capture.width - 5);
      expect([...capture.data.subarray(marker, marker + 4)]).toEqual([25, 108, 145, 255]);
      expect(
        reports
          .slice(0, 3)
          .every((report: { steps: { status: string }[] }) =>
            report.steps.every((step) => step.status === "success"),
          ),
      ).toBe(true);
      expect(reports[0].security).toMatchObject({
        renderer_sandbox: true,
        isolated_session: true,
        node_integration_disabled: true,
        outer_appcontainer: false,
      });
      expect(
        JSON.parse(await readFile(join(root, "cleanup.json"), "utf8")),
      ).toEqual({ remaining: 0, studioAlive: true });
      expect(await readdir(join(root, "scratch"))).toEqual([]);
      await writeFile(join(root, "retire"), "");
      expect((await once(service, "exit"))[0], errors).toBe(0);
    } finally {
      browser?.kill();
      service?.kill();
      tcp.close();
      udp.close();
      await rm(root, { recursive: true, force: true });
    }
  },
  60000,
);
