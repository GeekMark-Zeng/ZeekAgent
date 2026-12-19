import { EventEmitter } from "node:events";
import { mkdir, mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import { join, resolve, sep } from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ControlledDownloads } from "../../apps/desktop/browser/downloads";

let root: string;
let session: EventEmitter;
let contents: EventEmitter & { mainFrame: object; getURL: () => string };
let controller: ControlledDownloads;
beforeEach(async () => {
  const owner = resolve(
    ".dev/studio-client/tmp/browser-download-boundaries",
  );
  await mkdir(owner, { recursive: true });
  root = await mkdtemp(join(owner, "run-"));
  if (!root.startsWith(owner + sep))
    throw new Error("Test directory escaped its owner.");
  session = new EventEmitter();
  contents = Object.assign(new EventEmitter(), {
    mainFrame: {},
    getURL: () => "https://preview.zeek.invalid/index.html",
  });
  controller = new ControlledDownloads(
    session as never,
    contents as never,
    root,
  );
});
afterEach(async () => {
  controller.dispose();
  vi.useRealTimers();
  await rm(root, { recursive: true, force: true });
});
function item(total = 1, origin = "https://preview.zeek.invalid") {
  return Object.assign(new EventEmitter(), {
    getTotalBytes: () => total,
    getReceivedBytes: () => total,
    getInitiatorOrigin: () => origin,
    getFilename: () => "../../outside.json",
    getMimeType: () => "application/json",
    setSavePath: vi.fn(),
    cancel: vi.fn(),
  });
}

it("denies unsolicited downloads without selecting any host destination", () => {
  const download = item();
  const event = { preventDefault: vi.fn() };
  session.emit("will-download", event, download, contents, contents.mainFrame);
  expect(event.preventDefault).toHaveBeenCalledOnce();
  expect(download.setSavePath).not.toHaveBeenCalled();
});

it.each(["frame", "origin", "size"])(
  "rejects an admitted click crossing the %s boundary",
  async (boundary) => {
    const download = item(
      boundary === "size" ? 16 * 1024 * 1024 + 1 : 1,
      boundary === "origin" ? "https://unrelated.invalid" : undefined,
    );
    const event = { preventDefault: vi.fn() };
    await expect(
      controller.capture(async () => {
        session.emit(
          "will-download",
          event,
          download,
          contents,
          boundary === "frame" ? {} : contents.mainFrame,
        );
      }, 1),
    ).rejects.toThrow("boundary");
    expect(event.preventDefault).toHaveBeenCalledOnce();
    expect(download.setSavePath).not.toHaveBeenCalled();
    expect(await readdir(root)).toEqual([]);
  },
);

it("cancels an unfinished capture when the owned page is closed", async () => {
  const download = item();
  const capture = controller.capture(async () => {
    session.emit(
      "will-download",
      { preventDefault: vi.fn() },
      download,
      contents,
      contents.mainFrame,
    );
  }, 1);
  contents.emit("destroyed");
  await expect(capture).rejects.toThrow("owner closed");
  expect(download.cancel).toHaveBeenCalled();
  expect(download.setSavePath.mock.calls[0][0]).toMatch(
    /download-1-[a-f\d-]+\.bin$/,
  );
  expect(await readdir(root)).toEqual([]);
});

it("bounds a missing download without repeating the triggering click", async () => {
  vi.useFakeTimers();
  const click = vi.fn(async () => {});
  const capture = controller.capture(click, 1);
  const assertion = expect(capture).rejects.toThrow("10 seconds");
  await vi.advanceTimersByTimeAsync(10000);
  await assertion;
  expect(click).toHaveBeenCalledOnce();
});

it("removes an oversized completed file instead of publishing it", async () => {
  const download = item();
  await expect(
    controller.capture(async () => {
      session.emit(
        "will-download",
        { preventDefault: vi.fn() },
        download,
        contents,
        contents.mainFrame,
      );
      await writeFile(
        download.setSavePath.mock.calls[0][0],
        Buffer.alloc(16 * 1024 * 1024 + 1),
      );
      download.emit("done", {}, "completed");
    }, 1),
  ).rejects.toThrow("byte boundary");
  expect(await readdir(root)).toEqual([]);
});

it("does not select files from missing or closed download ownership", async () => {
  const select = vi.fn(async () => {});
  await expect(controller.upload(select, 0)).rejects.toThrow(
    "No completed download",
  );
  controller.dispose();
  await expect(controller.upload(select, 0)).rejects.toThrow(
    "No completed download",
  );
  expect(select).not.toHaveBeenCalled();
});

it("rejects changed downloaded bytes before touching a file input", async () => {
  const download = item();
  await controller.capture(async () => {
    session.emit(
      "will-download",
      { preventDefault: vi.fn() },
      download,
      contents,
      contents.mainFrame,
    );
    await writeFile(download.setSavePath.mock.calls[0][0], "original");
    download.emit("done", {}, "completed");
  }, 1);
  await writeFile(download.setSavePath.mock.calls[0][0], "tampered");
  const select = vi.fn(async () => {});
  await expect(controller.upload(select, 0)).rejects.toThrow(
    "changed before upload",
  );
  expect(select).not.toHaveBeenCalled();
});

async function captureLedger() {
  const download = item();
  const original = Buffer.from('{"orders":[{"date":"2024-02-29"}]}');
  const captured = await controller.capture(async () => {
    session.emit(
      "will-download",
      { preventDefault: vi.fn() },
      download,
      contents,
      contents.mainFrame,
    );
    await writeFile(download.setSavePath.mock.calls[0][0], original);
    download.emit("done", {}, "completed");
  }, 1);
  return { original, captured };
}

it("selects a derived invalid calendar fixture without replacing the owned export or its receipt", async () => {
  const { original, captured } = await captureLedger();
  const files: Buffer[] = [];
  const select = async (file: { buffer: Buffer }) => {
    files.push(file.buffer);
  };
  const receipt = await controller.upload(select, 0, {
    kind: "replace",
    path: ["orders", 0, "date"],
    value: "2024-02-30",
  });
  await controller.upload(select, 0);
  expect(JSON.parse(files[0].toString())).toEqual({
    orders: [{ date: "2024-02-30" }],
  });
  expect(files[1]).toEqual(original);
  expect(receipt).toMatchObject({
    source_sha256: captured.value.sha256,
    fixture_kind: "replace",
  });
  expect(receipt.sha256).not.toBe(captured.value.sha256);
});

it("can submit deliberately malformed JSON while preserving the original backup", async () => {
  const { original } = await captureLedger();
  const files: Buffer[] = [];
  const select = async (file: { buffer: Buffer }) => {
    files.push(file.buffer);
  };
  await controller.upload(select, 0, { kind: "invalid_json" });
  await controller.upload(select, 0);
  expect(() => JSON.parse(files[0].toString())).toThrow();
  expect(files[1]).toEqual(original);
});

it("rejects a fixture naming a missing field before selecting any file", async () => {
  await captureLedger();
  const select = vi.fn(async () => {});
  await expect(
    controller.upload(select, 0, {
      kind: "replace",
      path: ["orders", 1, "date"],
      value: "2024-02-30",
    }),
  ).rejects.toThrow(/existing/i);
  expect(select).not.toHaveBeenCalled();
});
