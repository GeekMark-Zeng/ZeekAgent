// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { CheckpointsPanel } from "../../apps/studio/src/features/conversation/CheckpointsPanel";
import { ChangesPanel } from "../../apps/studio/src/features/changes/ChangesPanel";
import type { DeliveryChange } from "../../apps/studio/src/features/changes/use-change-overview";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
const paths = [
  "one.js",
  "two.js",
  "three.js",
  "four.js",
  "five.js",
  "six.js",
  "dir/seven.js",
];
const row = {
  source_run_id: "historical",
  generation: 2,
  superstep: 8,
  checkpoint_ref: {
    checkpoint_id: "earlier",
    thread_id: "thread",
    checkpoint_ns: "",
  },
  recoverable: true,
  changed_paths: paths.slice(0, 4),
  changed_path_count: 7,
  outcome_counts: { passed: 4, blocked: 1 },
};
function setup(language = "en", requirement = "Restore saved orders", reasons?: string[]) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language }),
  );
  const client = clientContext();
  client.api.set(
    "listCheckpoints",
    { path: { session_id: "s" } },
    { items: [row] },
  );
  const calls: string[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getCheckpointDetails") {
      expect(options.path).toEqual({
        session_id: "s",
        checkpoint_id: "earlier",
      });
      expect(options.query.run_id).toBe("historical");
      const { section, offset = 0 } = options.query;
      calls.push(section);
      const criteria =
        section === "blocked"
          ? [
              {
                check: "acceptance",
                requirement,
                ...(reasons && options.query.include_reasons && { reasons }),
                evidence: "Offline reload was not exercised.",
              },
            ]
          : ["Totals", "Search", "Update", "Undo"].map((requirement) => ({
              check: "acceptance",
              requirement,
              evidence: "Recorded.",
            }));
      const all = section === "paths" ? paths : criteria;
      return {
        data: {
          session_id: "s",
          source_run_id: "historical",
          checkpoint_id: "earlier",
          section,
          total: all.length,
          next_offset: offset + 3 < all.length ? offset + 3 : null,
          paths: section === "paths" ? paths.slice(offset, offset + 3) : [],
          items: section === "paths" ? [] : criteria.slice(offset, offset + 3),
        },
      };
    }
    if (op === "getRunChangeDiff")
      return {
        data: { diff: "@@ -1 +1 @@\n-before\n+saved checkpoint bytes" },
      };
    return { data: { items: [] } };
  });
  function Session() {
    const [selected, select] = useState<DeliveryChange>();
    return selected ? (
      <ChangesPanel
        session={{ id: "s" }}
        delivery={selected}
        onDeliveryChange={select}
      />
    ) : (
      <CheckpointsPanel sessionId="s" onOpenChange={select} />
    );
  }
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <Session />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return calls;
}
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  localStorage.clear();
});
it("distinguishes the localized service blocker from the original observation", async () => {
  const launch = "The actual command entry could not be verified.";
  setup("zh-CN", "Restart the CLI", [launch]);
  fireEvent.click(screen.getByRole("button", { name: "1 \u9879\u53d7\u963b" }));
  expect(await screen.findByText("Restart the CLI")).toBeTruthy();
  expect(screen.getByText("\u65e0\u6cd5\u6838\u5b9e\u5b9e\u9645\u542f\u52a8\u7684\u547d\u4ee4\u884c\u5165\u53e3\u3002")).toBeTruthy();
  const original = screen.getByText("Offline reload was not exercised.");
  expect(original.closest("[data-no-i18n]")).toBeTruthy();
  expect(screen.queryByText(launch)).toBeNull();
});

it("localizes the built-in identity check and preserves the recorded evidence verbatim", async () => {
  const original = "Distinguish entity collisions from repeated references. Verify that IDs remain unambiguous during creation, import and update. If inapplicable, inspect the original source.";
  setup("zh-CN", original);
  fireEvent.click(screen.getByRole("button", { name: "1 \u9879\u53d7\u963b" }));
  const label = await screen.findByText(/\u533a\u5206\u6807\u8bc6\u51b2\u7a81\u548c\u91cd\u590d\u5f15\u7528/);
  expect(label.getAttribute("title")).toBe(original);
  expect(screen.getByText("Offline reload was not exercised.")).toBeTruthy();
});

it("opens each verdict on demand and shows only its saved requirements and evidence", async () => {
  const calls = setup();
  expect(calls).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "1 blocked" }));
  expect(await screen.findByText("Restore saved orders")).toBeTruthy();
  expect(screen.getByText("Offline reload was not exercised.")).toBeTruthy();
  expect(screen.queryByText("Totals")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "4 passed" }));
  expect(await screen.findByText("Undo")).toBeTruthy();
  expect(screen.queryByText("Restore saved orders")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "4 passed" }));
  expect(screen.queryByText("Undo")).toBeNull();
  expect(calls).toEqual(["blocked", "passed", "passed"]);
});
it("expands every path, collapses to the sample and opens the chosen historical file in Changes", async () => {
  setup();
  expect(screen.queryByRole("button", { name: "dir/seven.js" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "And 3 more paths" }));
  expect(
    await screen.findByRole("button", { name: "dir/seven.js" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show fewer files" }));
  expect(screen.queryByRole("button", { name: "dir/seven.js" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "And 3 more paths" }));
  fireEvent.click(await screen.findByRole("button", { name: "dir/seven.js" }));
  const file = await screen.findByRole("treeitem", { name: "dir/seven.js" });
  expect(file.getAttribute("aria-selected")).toBe("true");
  expect(
    within(screen.getByLabelText("File diff")).getByText("dir/seven.js"),
  ).toBeTruthy();
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
      path: { run_id: "historical" },
      query: { path: "dir/seven.js", view: "diff", checkpoint_id: "earlier" },
    }),
  );
  expect(
    bridge.request.mock.calls.some(([op]) => op === "getSessionFileChanges"),
  ).toBe(false);
});
it("opens a visible path immediately and completes the checkpoint file tree", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "two.js" }));
  expect(
    screen
      .getByRole("treeitem", { name: "two.js" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(
    await screen.findByRole("treeitem", { name: "dir/seven.js" }),
  ).toBeTruthy();
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
      path: { run_id: "historical" },
      query: { path: "two.js", view: "diff", checkpoint_id: "earlier" },
    }),
  );
});
