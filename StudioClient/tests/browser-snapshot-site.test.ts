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

it("delivers an HTTP write only to the scenario's mounted application", async () => {
  const { ses, handlers } = sessionFixture();
  const requests: string[] = [];
  const site = await snapshotSite(ses, "http", "C:/owned/scratch", "index.html",
    async () => ({ status: 200, body: new TextEncoder().encode("page") }), {
      mount: "/api",
      async exchange(request) {
        requests.push([request.method, request.path, request.contentType, new TextDecoder().decode(request.body)].join(" "));
        return { status: 201, headers: { "Content-Type": "application/json" },
          body: new TextEncoder().encode('{"record_id":"7"}') };
      },
    },
  );
  const send = (path: string) => handlers.get("http")!(new Request(new URL(path, site.entryUrl), {
    method: "POST", body: "{}", headers: { "Content-Type": "application/json" },
  }));
  try {
    const saved = await send("/api/records?draft=1");
    expect(saved.status).toBe(201);
    expect(await saved.json()).toEqual({ record_id: "7" });
    expect((await send("/api-other/records")).status).toBe(403);
    expect((await fetch(new URL("/api/records", site.entryUrl), { method: "POST" })).status).toBe(403);
    expect(requests).toEqual(["POST /api/records?draft=1 application/json {}"]);
  } finally {
    await site.close();
  }
});
