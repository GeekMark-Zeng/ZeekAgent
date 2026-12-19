// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../packages/desktop-bridge/channel-client";
import { WorkspaceFilePreview } from "../../apps/studio/src/features/workspaces/WorkspaceFilePreview";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<typeof import("../../packages/desktop-bridge/channel-client")>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("shows highlighted source with a separate line-number gutter and preserves empty lines", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const source =
    'const label = "<script>alert(1)</script>";\r\n\r\nconsole.log(label);\r\n';
  vi.mocked(request).mockImplementation(
    async (_op, options = {}) =>
      ({
        data:
          options.query?.path === "."
            ? {
                kind: "directory",
                path: ".",
                entries: [{ path: "app.js", kind: "file" }],
              }
            : {
                kind: "text",
                path: "app.js",
                page: {
                  document_id: "b".repeat(32),
                  view: "after",
                  offset: 0,
                  total_rows: 4,
                  page_size: 64,
                  comparison_status: "ready",
                  rows: source.split("\r\n").map((content, index) => ({
                    number: index + 1,
                    content,
                    kind: "normal",
                    continuation: false,
                    no_newline: false,
                  })),
                },
              },
      }) as never,
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({ connected: true })}>
        <WorkspaceFilePreview workspaceId="workspace" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "app.js" }));
  const contents = await screen.findByRole("region", { name: "File contents" });
  await waitFor(() =>
    expect(contents.querySelector(".hljs-keyword")?.textContent).toBe("const"),
  );
  expect(
    Array.from(
      contents.querySelectorAll("code"),
      (code) => code.textContent,
    ).join("\n"),
  ).toBe(source.replace(/\r\n/g, "\n"));
  expect(
    Array.from(
      contents.querySelectorAll(".line-number"),
      (line) => line.textContent,
    ),
  ).toEqual(["1", "2", "3", "4"]);
  expect(contents.querySelector("script")).toBeNull();
});

it("drops an outstanding file read when the current workspace changes", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  let finish!: () => void;
  let oldSignal: AbortSignal | undefined;
  vi.mocked(request).mockImplementation(async (_op, options = {}) => {
    if (options.query?.path === ".")
      return {
        data: {
          kind: "directory",
          path: ".",
          entries: [
            { path: options.path!.workspace_id + ".html", kind: "file" },
          ],
        },
      } as never;
    oldSignal = options.signal;
    await new Promise<void>((resolve) => {
      finish = resolve;
    });
    return {
      data: { path: "first.html", kind: "text", text: "old workspace content" },
    } as never;
  });
  const context = clientContext({ connected: true });
  const content = (id: string) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <WorkspaceFilePreview workspaceId={id} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(content("first"));
  fireEvent.click(await screen.findByRole("button", { name: "first.html" }));
  view.rerender(content("second"));
  expect(
    await screen.findByRole("button", { name: "second.html" }),
  ).toBeTruthy();
  await act(async () => finish());
  expect(oldSignal?.aborted).toBe(true);
  expect(screen.queryByText("old workspace content")).toBeNull();
  expect(screen.queryByRole("button", { name: "first.html" })).toBeNull();
});

it("restarts a paginated tree on a new connection to the same endpoint and workspace", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  let restored = false;
  vi.mocked(request).mockImplementation(async (_op, options = {}) => {
    const offset = Number(options.query?.offset);
    const files = restored ? ["fresh.txt"] : ["old.txt", "second.txt"];
    return {
      data: {
        kind: "directory",
        path: ".",
        entries: files.slice(offset, offset + 1).map((path) => ({ path, kind: "file" })),
        next_offset: offset + 1 < files.length ? offset + 1 : null,
      },
    } as never;
  });
  const context = clientContext();
  const display = (connected: boolean) => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context, connected }}>
        <WorkspaceFilePreview workspaceId="workspace" />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(display(true));
  fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
  await screen.findByRole("button", { name: "second.txt" });
  expect(screen.getByRole("button", { name: "old.txt" })).toBeTruthy();

  context.api.clear();
  view.rerender(display(false));
  restored = true;
  await act(async () => view.rerender(display(true)));
  expect(vi.mocked(request).mock.calls.map(([, options]) => options?.query?.offset)).toEqual([0, 1, 0]);
  expect(screen.getByRole("button", { name: "fresh.txt" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "old.txt" })).toBeNull();
  expect(screen.queryByRole("button", { name: "second.txt" })).toBeNull();
});

it("jumps to the end of a large file with bounded pages and mounted rows", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const total = 10_001;
  vi.mocked(request).mockImplementation(async (_op, options = {}) => {
    if (options.query?.path === ".")
      return {
        data: {
          kind: "directory",
          path: ".",
          entries: [{ path: "large.ts", kind: "file" }],
        },
      } as never;
    const offset = Number(options.query?.offset || 0);
    return {
      data: {
        path: "large.ts",
        kind: "text",
        page: {
          document_id: "a".repeat(32),
          view: "after",
          offset,
          total_rows: total,
          page_size: 64,
          comparison_status: "ready",
          rows: Array.from(
            { length: Math.min(64, total - offset) },
            (_, index) => ({
              number: offset + index + 1,
              kind: "normal",
              content:
                offset + index === total - 1
                  ? "const tail = 'end';"
                  : `const value_${offset + index} = 0;`,
              continuation: false,
              no_newline: false,
            }),
          ),
        },
      },
    } as never;
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({ connected: true })}>
        <WorkspaceFilePreview workspaceId="workspace" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "large.ts" }));
  const contents = await screen.findByRole("region", { name: "File contents" });
  await waitFor(() =>
    expect(contents.textContent).toContain("const value_0 = 0;"),
  );
  fireEvent.keyDown(contents, { key: "End" });
  await waitFor(() =>
    expect(contents.textContent).toContain("const tail = 'end';"),
  );
  expect(contents.textContent).toContain("10001");
  expect(contents.querySelectorAll(".code-line").length).toBeLessThan(100);
  const reads = vi
    .mocked(request)
    .mock.calls.filter(([, options]) => options?.query?.path === "large.ts");
  expect(reads.length).toBeLessThan(12);
  expect(
    reads.some(([, options]) => options?.query?.document_id === "a".repeat(32)),
  ).toBe(true);
});
