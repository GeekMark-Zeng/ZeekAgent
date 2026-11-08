import type { Session } from "electron";
import { expect, it } from "vitest";
import { snapshotSite } from "../desktop/browser/snapshot-site";

function sessionFixture() {
  const handlers = new Map<string, (request: Request) => Promise<Response>>();
  const ses = {
    protocol: {
      handle: (
        scheme: string,
        handler: (request: Request) => Promise<Response>,
      ) => handlers.set(scheme, handler),
    },
  } as unknown as Session;
  return { ses, handlers };
}

it("requires a private lease at the loopback server and closes its listener", async () => {
  const { ses, handlers } = sessionFixture();
  const reads: string[] = [];
  const site = await snapshotSite(
    ses,
    "http",
    "C:/owned/scratch",
    "app/index.html",
    async (url) => {
      reads.push(url);
      return { status: 200, body: new TextEncoder().encode("owned bytes") };
    },
  );
  try {
    expect((await fetch(site.entryUrl)).status).toBe(403);
    expect(reads).toEqual([]);
    const response = await handlers.get("http")!(new Request(site.entryUrl));
    expect(await response.text()).toBe("owned bytes");
    expect(reads).toEqual(["https://preview.zeek.invalid/app/index.html"]);
    expect(
      (await handlers.get("http")!(new Request("http://127.0.0.1:1/private")))
        .status,
    ).toBe(403);
    expect(reads).toHaveLength(1);
  } finally {
    await site.close();
  }
  await expect(fetch(site.entryUrl)).rejects.toThrow();
});

it("maps only the owned file namespace and never reads arbitrary host files", async () => {
  const { ses, handlers } = sessionFixture();
  const reads: string[] = [];
  const site = await snapshotSite(
    ses,
    "file",
    "C:/owned/scratch",
    "app/index.html",
    async (url) => {
      reads.push(url);
      return { status: 200, body: new TextEncoder().encode("snapshot") };
    },
  );
  try {
    expect(new URL(site.entryUrl).protocol).toBe("file:");
    expect(
      await (await handlers.get("file")!(new Request(site.entryUrl))).text(),
    ).toBe("snapshot");
    for (const path of [
      "file:///C:/Windows/win.ini",
      site.entryUrl + "/../../../../outside",
    ])
      expect((await handlers.get("file")!(new Request(path))).status).toBe(403);
    expect(reads).toEqual(["https://preview.zeek.invalid/app/index.html"]);
  } finally {
    await site.close();
  }
});
