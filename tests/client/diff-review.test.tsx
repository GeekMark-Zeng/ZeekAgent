// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { Schemas } from "../../packages/client-sdk/generated/models";
import { FileChangeDetails } from "../../apps/studio/src/features/changes/FileChangeDetails";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
type Row = Schemas["ChangeTextRow"];
const row = (kind: Row["kind"], number: number | null, content: string): Row => ({ kind, number, content });

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  localStorage.clear();
});

const sample = [
  row("normal", 1, "header"),
  row("removed", 2, "let price = 35;"),
  row("added", 2, "let price = 48;"),
  row("added", 3, "total += price;"),
  row("normal", 4, "footer"),
  row("removed", 4, "return total;"),
  row("added", 5, "  return total;"),
];

async function setup(rows = sample, spans?: number[][], full = rows) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (_operation, { query }) => {
    const offset = query.offset ?? 0;
    const all =
      query.view === "full"
        ? full
        : query.view === "before"
          ? full.filter((r) => r.kind !== "added")
          : query.view === "after"
            ? full.filter((r) => r.kind !== "removed")
            : rows;
    return {
      status: 200,
      headers: {},
      data: {
        page: {
          document_id: "locked",
          view: query.view,
          offset,
          page_size: 64,
          total_rows: all.length,
          comparison_status: "ready",
          change_spans: offset ? undefined : spans,
          rows: all.slice(offset, offset + 64),
        },
      },
    };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <FileChangeDetails
          source="agent"
          identifier="run"
          file={{ path: "fee.js" }}
          deliveryMessageId="receipt"
          observation="version"
          refreshing={false}
          onRefresh={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return screen.findByRole("region", { name: "File contents" });
}

const button = (name: string) => screen.getByRole("button", { name });
const lines = (label: string) =>
  [...screen.getByRole("region", { name: label }).querySelectorAll("code")].map((node) => node.textContent);

it("switches the same recorded version between aligned panes and inline with icon tips", async () => {
  await setup();
  const split = button("Side by side");
  expect(split.textContent).toBe("");
  expect(split.getAttribute("data-tooltip")).toBe("Side by side");
  fireEvent.click(split);
  expect(lines("Before change")).toEqual(["header", "let price = 35;", "", "footer", "return total;"]);
  expect(lines("After change")).toEqual([
    "header",
    "let price = 48;",
    "total += price;",
    "footer",
    "  return total;",
  ]);
  expect(screen.getByRole("region", { name: "After change" }).querySelector("mark")?.textContent).toBe("48");
  fireEvent.click(button("Unified diff"));
  expect(screen.queryByRole("region", { name: "After change" })).toBeNull();
  expect(lines("File contents")).toEqual(sample.map((r) => r.content));
  expect(bridge.request).toHaveBeenCalledTimes(1);
});

it("pairs a replacement across pages without reading the intervening document", async () => {
  const rows = ["removed", "added"].flatMap((kind) =>
    Array.from({ length: 6400 }, (_, i) => row(kind as Row["kind"], i + 1, kind + "-" + (i + 1))),
  );
  await setup(rows, [[0, 6400, 6400, 6400, 6400]]);
  fireEvent.click(button("Side by side"));
  await waitFor(() => expect(lines("After change")).toContain("added-1"));
  expect(lines("Before change")).toContain("removed-1");
  fireEvent.keyDown(screen.getByRole("region", { name: "Before change" }), { key: "End" });
  await waitFor(() => expect(lines("After change")).toContain("added-6400"));
  expect(lines("Before change")).toContain("removed-6400");
  expect(bridge.request.mock.calls.length).toBeLessThan(14);
  for (const [op, options] of bridge.request.mock.calls.slice(1)) {
    expect(op).toBe("getRunChangeDiff");
    expect(options.query).toMatchObject({
      document_id: "locked",
      path: "fee.js",
      delivery_message_id: "receipt",
    });
  }
});

it("ignores whitespace-only changes on request and restores the original comparison", async () => {
  await setup();
  fireEvent.click(button("More diff options"));
  fireEvent.click(button("Ignore whitespace"));
  await waitFor(() => expect(lines("File contents")).not.toContain("  return total;"));
  expect(lines("File contents")).toContain("let price = 48;");
  fireEvent.click(button("Ignore whitespace"));
  await waitFor(() => expect(lines("File contents")).toEqual(sample.map((r) => r.content)));
});

it("finds an off-screen match using the pinned document and restores focus on Escape", async () => {
  const area = await setup(
    Array.from({ length: 140 }, (_, i) => row("added", i + 1, "Ticket " + i)),
    [[0, 0, 140, 0, 140]],
  );
  fireEvent.keyDown(area, { key: "f", ctrlKey: true });
  const find = screen.getByRole("searchbox", { name: "Find in file" });
  fireEvent.change(find, { target: { value: "Ticket 139" } });
  fireEvent.keyDown(find, { key: "Enter" });
  await waitFor(() => expect(within(area).getByText("Ticket 139").closest("mark")).toBeTruthy());
  fireEvent.keyDown(find, { key: "Escape" });
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(document.activeElement).toBe(area);
});

it("opens hidden context and both original file views with the same receipt", async () => {
  const area = await setup([row("context", null, "⋯ 1 ⋯"), ...sample.slice(1)], undefined, sample);
  fireEvent.click(within(area).getByRole("button", { name: "Expand unchanged lines" }));
  await waitFor(() => expect(lines("File contents")).toContain("header"));
  fireEvent.click(button("More diff options"));
  fireEvent.click(button("Before change"));
  await waitFor(() => expect(lines("File contents")).not.toContain("let price = 48;"));
  expect(lines("File contents")).toContain("let price = 35;");
  expect(bridge.request).toHaveBeenCalledWith(
    "getRunChangeDiff",
    expect.objectContaining({
      query: {
        view: "before",
        offset: 0,
        document_id: "locked",
        path: "fee.js",
        delivery_message_id: "receipt",
      },
    }),
  );
});

it("filters indentation inside a mixed replacement without concealing the substantive edit", async () => {
  await setup([
    row("removed", 1, "  first"),
    row("removed", 2, "old value"),
    row("added", 1, "first"),
    row("added", 2, "new value"),
  ]);
  fireEvent.click(button("More diff options"));
  fireEvent.click(button("Ignore whitespace"));
  await waitFor(() => expect(lines("File contents")).toEqual(["old value", "new value"]));
  fireEvent.click(button("Side by side"));
  expect(lines("Before change")).toEqual(["old value"]);
  expect(lines("After change")).toEqual(["new value"]);
});

it("aligns logical replacements and finds text spanning segments of one long source line", async () => {
  await setup([
    row("removed", 1, "line"),
    { ...row("removed", 1, "tail"), continuation: true },
    row("removed", 2, "before"),
    row("added", 1, "short"),
    row("added", 2, "after"),
  ]);
  fireEvent.click(button("Side by side"));
  await waitFor(() => expect(lines("After change")).toEqual(["short", "", "after"]));
  fireEvent.click(button("Find in file"));
  const search = screen.getByRole("searchbox", { name: "Find in file" });
  fireEvent.change(search, { target: { value: "netai" } });
  fireEvent.keyDown(search, { key: "Enter" });
  await waitFor(() =>
    expect([...document.querySelectorAll(".review-match")].map((m) => m.textContent)).toEqual(["ne", "tai"]),
  );
});

it("shows whitespace markers without replacing text selected for copying", async () => {
  await setup();
  fireEvent.click(button("More diff options"));
  fireEvent.click(button("Show whitespace"));
  expect(lines("File contents")).toEqual(sample.map((item) => item.content));
});

it("does not scan all pages to jump to a source line near the end of a large addition", async () => {
  const size = 9600;
  const rows = Array.from({ length: size }, (_, i) => row("added", i + 1, "value_" + (i + 1)));
  const area = await setup(rows, [[0, 0, size, 0, size]]);
  fireEvent.keyDown(area, { key: "g", ctrlKey: true });
  const input = screen.getByRole("searchbox", { name: "Go to line" });
  fireEvent.change(input, { target: { value: "9577" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(within(area).getByText("value_9577").closest("mark")).toBeTruthy());
  expect(bridge.request.mock.calls.map(([, options]) => options.query.offset ?? 0)).toEqual([0, 9536]);
});

it("uses the changed version's actual line after a replacement and returns to the first hunk with F7", async () => {
  const area = await setup();
  fireEvent.keyDown(area, { key: "F7" });
  expect(area.querySelector(".current-change code")?.textContent).toBe("let price = 35;");
  fireEvent.keyDown(area, { key: "F7" });
  expect(area.querySelector(".current-change code")?.textContent).toBe("return total;");
  fireEvent.keyDown(area, { key: "F7" });
  expect(area.querySelector(".current-change code")?.textContent).toBe("let price = 35;");
  fireEvent.keyDown(area, { key: "g", ctrlKey: true });
  const input = screen.getByRole("searchbox", { name: "Go to line" });
  fireEvent.change(input, { target: { value: "4" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(area.querySelector(".review-match")?.textContent).toBe("footer"));
});

it("rejects a counterpart from another snapshot instead of mixing two documents", async () => {
  // With word highlighting off the second side is first read on switching to the split view.
  localStorage.setItem("studio-diff-layout", JSON.stringify({ highlight: false }));
  const rows = ["removed", "added"].flatMap((kind) =>
    Array.from({ length: 200 }, (_, i) => row(kind as Row["kind"], i + 1, kind + "-" + i)),
  );
  await setup(rows, [[0, 200, 200, 200, 200]]);
  expect(bridge.request).toHaveBeenCalledTimes(1);
  bridge.request.mockResolvedValue({
    data: {
      page: {
        document_id: "changed",
        view: "diff",
        offset: 192,
        page_size: 64,
        total_rows: 400,
        comparison_status: "ready",
        rows: rows.slice(192, 256).map(item => ({ ...item, content: "wrong data" })),
      },
    },
  });
  fireEvent.click(button("Side by side"));
  expect((await screen.findByRole("alert")).textContent).toContain("expired");
  expect(bridge.request.mock.calls[1][1].query).toMatchObject({ offset: 192, document_id: "locked" });
  expect(screen.queryByText("wrong data")).toBeNull();
});

it("keeps a submitted find request while the original context is opening", async () => {
  await setup([row("context", null, "⋯ 1 ⋯"), ...sample.slice(1)], undefined, sample);
  fireEvent.click(button("Find in file"));
  const input = screen.getByRole("searchbox", { name: "Find in file" });
  fireEvent.change(input, { target: { value: "header" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(document.querySelector(".review-match")?.textContent).toBe("header"));
});

it("aligns replacements across page boundaries with an older unindexed service", async () => {
  const rows = ["removed", "added"].flatMap((kind) =>
    Array.from({ length: 96 }, (_, i) => row(kind as Row["kind"], i + 1, kind + "-" + i)),
  );
  await setup(rows);
  fireEvent.click(button("Side by side"));
  await waitFor(() => expect(lines("After change")[1]).toBe("added-1"));
  expect(lines("Before change")[1]).toBe("removed-1");
  expect(bridge.request.mock.calls.map(([, options]) => options.query.offset ?? 0)).toEqual([0, 64, 128]);
});

it("does not silently keep ignoring whitespace when a different file is opened", async () => {
  await setup();
  fireEvent.click(button("Side by side"));
  fireEvent.click(button("More diff options"));
  fireEvent.click(button("Ignore whitespace"));
  await waitFor(() => expect(lines("Before change")).not.toContain("return total;"));
  cleanup();
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <FileChangeDetails
          source="agent"
          identifier="another-run"
          file={{ path: "other.js" }}
          deliveryMessageId="new-record"
          observation="other"
          refreshing={false}
          onRefresh={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await screen.findByRole("region", { name: "After change" });
  expect(lines("Before change")).toContain("return total;");
  expect(lines("After change")).toContain("  return total;");
});

it("keeps the expanded hunk in view after measuring a large editor font", async () => {
  const style = document.createElement("style");
  style.textContent = ".review-line { font-size: 24px; }";
  document.head.append(style);
  try {
    const hidden = Array.from({ length: 234 }, (_, i) => row("normal", i + 1, "unchanged-" + i));
    const shown = [row("normal", 235, "onShortcut"), row("normal", 236, "key"), row("normal", 237, "event"),
      row("removed", 238, "old"), row("added", 238, "new")];
    const tail = Array.from({ length: 200 }, (_, i) => row("normal", i + 239, "tail-" + i));
    const folded = [row("context", null, "234"), ...shown, row("context", null, "200")];
    const area = await setup(folded, [[237, 1, 1, 1, 1]], [...hidden, ...shown, ...tail]);
    fireEvent.click(within(area).getAllByRole("button", { name: "Expand unchanged lines" })[0]);
    await waitFor(() => expect(lines("File contents")).toContain("onShortcut"));
    expect(lines("File contents")).toContain("new");
  } finally {
    style.remove();
  }
});
