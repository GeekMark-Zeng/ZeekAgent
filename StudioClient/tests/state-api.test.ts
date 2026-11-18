import { beforeEach, describe, expect, it, vi } from "vitest";
const transport = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => transport);
import { CoreApi } from "../src/state/api";
import {
  validateBody,
  editableValues,
  getOperation,
  defaultValue,
} from "../src/contracts/schema-tools";
import { schemas } from "../src/contracts/schemas";
const response = (data: unknown) => ({
  status: 200,
  headers: { etag: '"1"' },
  data,
});
beforeEach(() => {
  transport.request.mockReset();
});
describe("CoreService resource cache", () => {
  it("does not restore an evicted query when its in-flight response arrives", async () => {
    let finish!: (value: unknown) => void;
    transport.request.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    const api = new CoreApi();
    const options = { path: { session_id: "s1" }, query: { after_version: 1 } };
    const pending = api.read("listSessionContexts", options);
    api.evict("listSessionContexts", options);
    finish(response({ items: [{ id: "old" }] }));
    await pending;
    expect(
      api.snapshot(api.key("listSessionContexts", options)).data,
    ).toBeUndefined();
  });
  it("keeps a cached query while another component still watches it", () => {
    const api = new CoreApi();
    const options = { path: { session_id: "s1" } };
    api.set("getSession", options, { id: "s1" });
    const unwatch = api.watch("getSession", options);
    api.evict("getSession", options);
    expect(api.snapshot(api.key("getSession", options)).data).toEqual({
      id: "s1",
    });
    unwatch();
    api.evict("getSession", options);
    expect(api.snapshot(api.key("getSession", options)).data).toBeUndefined();
  });
  it.each(["old first", "new first"])(
    "loads a fresh value after eviction while the old request is pending (%s)",
    async (order) => {
      const requests: ((value: unknown) => void)[] = [];
      transport.request.mockImplementation(
        () => new Promise((resolve) => requests.push(resolve)),
      );
      const api = new CoreApi();
      const options = { path: { session_id: "s1" } };
      const oldRead = api.read("getSession", options);
      api.evict("getSession", options);
      const freshRead = api.read("getSession", options);
      expect(requests).toHaveLength(2);
      if (order === "old first") {
        requests[0](response({ version: 1 }));
        await oldRead;
        const sameRead = api.read("getSession", options);
        expect(requests).toHaveLength(2);
        requests[1](response({ version: 2 }));
        await expect(sameRead).resolves.toEqual({ version: 2 });
      } else {
        requests[1](response({ version: 2 }));
        await freshRead;
        requests[0](response({ version: 1 }));
        await oldRead;
      }
      await expect(freshRead).resolves.toEqual({ version: 2 });
      expect(api.snapshot(api.key("getSession", options)).data).toEqual({
        version: 2,
      });
    },
  );
  it("does not deliver a previous connection mutation into the new service UI", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const api = new CoreApi();
    const pending = api.mutate("createSessionFromMessage", {
      body: {
        workspace_id: null,
        execution_mode: "trusted_local",
        input: { content_blocks: [{ type: "text", text: "Old service" }] },
      },
    });
    api.clear();
    complete(response({ id: "old-session" }));
    await expect(pending).rejects.toThrow("connection changed");
  });
  it("does not poll completed one-off reads when unrelated events arrive", async () => {
    transport.request.mockResolvedValue(response({ id: "artifact" }));
    const api = new CoreApi();
    await api.read("getArtifact", { path: { artifact_id: "artifact" } });
    api.refresh();
    expect(transport.request).toHaveBeenCalledTimes(1);
  });
  it("does not reuse an old ETag when a mutation replaces the cached resource", async () => {
    transport.request.mockResolvedValue(response({ id: "s1", version: 1 }));
    const api = new CoreApi();
    const options = { path: { session_id: "s1" } };
    await api.read("getSession", options);
    api.set("getSession", options, { id: "s1", version: 2 });
    expect(
      api.snapshot(api.key("getSession", options)).response,
    ).toBeUndefined();
  });
  it("keeps an accepted mutation when an older read finishes late", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockReturnValue(
      new Promise((resolve) => {
        complete = resolve;
      }),
    );
    const api = new CoreApi();
    const options = { path: { session_id: "s1" } };
    const pending = api.read("getSession", options);
    api.set("getSession", options, { id: "s1", version: 2 });
    complete(response({ id: "s1", version: 1 }));
    await pending;
    expect(api.snapshot(api.key("getSession", options)).data).toEqual({
      id: "s1",
      version: 2,
    });
  });
  it("holds filters and snapshot identity across frozen list pages", async () => {
    transport.request
      .mockResolvedValueOnce(
        response({
          items: [{ id: "s1" }],
          next_cursor: "page-2",
          snapshot_cursor: "snapshot-1",
        }),
      )
      .mockResolvedValueOnce(
        response({
          items: [{ id: "s2" }],
          next_cursor: null,
          snapshot_cursor: "snapshot-1",
        }),
      );
    const rows = await new CoreApi().list("listSessions", {
      query: { workspace_id: "w1", archived: false },
    });
    expect(rows.map((row) => row.id)).toEqual(["s1", "s2"]);
    expect(transport.request.mock.calls[1]).toEqual([
      "listSessions",
      {
        query: {
          workspace_id: "w1",
          archived: false,
          cursor: "page-2",
          snapshot_cursor: "snapshot-1",
        },
      },
    ]);
  });
  it("does not return or cache a resource read from a previous connection", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockReturnValue(
      new Promise((resolve) => {
        complete = resolve;
      }),
    );
    const api = new CoreApi();
    const pending = api.read("listSessions");
    api.clear();
    complete(response({ items: [{ id: "old-service" }] }));
    await expect(pending).rejects.toThrow(/connection changed/i);
    expect(api.snapshot(api.key("listSessions"))).toEqual({
      loading: false,
      loaded: false,
    });
  });
  it("shares concurrent reads of one resource", async () => {
    transport.request.mockResolvedValue(
      response({ id: "s1", title: "Current" }),
    );
    const api = new CoreApi();
    await Promise.all([
      api.read("getSession", { path: { session_id: "s1" } }),
      api.read("getSession", { path: { session_id: "s1" } }),
    ]);
    expect(transport.request).toHaveBeenCalledTimes(1);
    expect(
      api.snapshot(api.key("getSession", { path: { session_id: "s1" } })).data,
    ).toEqual({ id: "s1", title: "Current" });
  });
  it("refuses external snapshot links", async () => {
    await expect(
      new CoreApi().follow("https://example.com/api/v1/sessions"),
    ).rejects.toThrow("CoreService API");
    expect(transport.request).not.toHaveBeenCalled();
  });
});
describe("Service schema editing", () => {
  it("validates request bodies without runtime code generation", () => {
    const dynamic = vi.spyOn(globalThis, "Function").mockImplementation(() => {
      throw new Error("CSP blocks dynamic code");
    });
    try {
      expect(validateBody("patchSession", { title: "Updated" })).toEqual([]);
    } finally {
      dynamic.mockRestore();
    }
  });
  it("retains object properties alongside conditional allOf constraints", () => {
    expect(defaultValue(schemas.WriteScope)).toEqual({ scope: "user" });
  });
  it("rejects incomplete provider models before submission", () => {
    expect(
      validateBody("createProvider", {
        definition: {
          name: "Local",
          protocol: "openai_chat",
          base_url: "http://127.0.0.1:9000",
          model_profiles: [{ name: "custom" }],
        },
        write_scope: { kind: "user" },
      }).length,
    ).toBeGreaterThan(0);
  });
  it("preserves independent model definitions while excluding resource metadata", () => {
    const definition = {
      name: "Local",
      protocol: "openai_chat",
      base_url: "http://127.0.0.1:9000",
      model_profiles: [
        { name: "first", context_window_tokens: 9000, max_output_tokens: 1000 },
        {
          name: "second",
          context_window_tokens: 34000,
          max_output_tokens: 2000,
        },
      ],
    };
    expect(
      editableValues(getOperation("patchProvider").body, {
        id: "p1",
        version: 7,
        definition,
        enabled: true,
      }),
    ).toEqual({ definition, enabled: true });
  });
});
