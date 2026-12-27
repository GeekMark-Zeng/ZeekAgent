// @vitest-environment jsdom
import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { UnacceptedDelivery } from "../../apps/studio/src/features/hyperagent/DeliveryReceipt";
import { SettingsPage } from "../../apps/studio/src/features/settings/SettingsPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  desktopAvailable: () => false,
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const ok = (data: unknown) => ({ status: 200, headers: {}, data });
const defaults = {
  database_epoch: "local",
  version: 1,
  progress_in_conversation: false,
  stage_badge: true,
};
const source = {
  id: "report-a",
  kind: "progress",
  version: 1,
  digest: "digest-a",
  workspace_id: "ship",
  workspace_name: "Harbor",
  task_id: "work",
  session_id: "chat",
  run_id: "r",
  generation: 1,
  excerpt: "Counted pallets.",
  created_at: "2026-11-23T01:00:00Z",
};

it("summarizes a final blocker and links to the workspace inside the coordinator reply", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <UnacceptedDelivery objective={{ id: "goal", synthesis: { workspace_assessments: [{
      task_id: "work", workspace_name: "Harbor", status: "incomplete",
      blocker: "Reopening the saved journal was not exercised.",
      result: { ...source, kind: "result", excerpt: "Four command tests passed." },
    }], status: "blocked", reason: "workspace_acceptance_incomplete", assessment_digest: "sha256:case" } }} />
  </ClientTestContext></PreferencesProvider>);
  const reply = within(screen.getByText("Delivery did not pass acceptance").closest("article")!);
  expect(reply.getByText("Reopening the saved journal was not exercised.")).toBeTruthy();
  expect(reply.getByRole("button", { name: "Open workspace conversation · Harbor" })).toBeTruthy();
  expect(bridge.request).not.toHaveBeenCalled();
});

it("does not present a past review as the cause of a later interrupted run", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <UnacceptedDelivery objective={{ id: "goal", synthesis: { workspace_assessments: [{
      task_id: "work", workspace_name: "Harbor", status: "failed",
      blocker: "Old verification result before the repair.",
      result: { ...source, kind: "result", excerpt: "The repair is ready." },
    }], status: "blocked", reason: "workspace_acceptance_incomplete" } }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.queryByText(/Old verification result/)).toBeNull();
  expect(screen.getByText("Execution stopped before verification could finish.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Open workspace conversation · Harbor" })).toBeTruthy();
});

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "keeps the objective toolbar, progress and composer controls inside a compact desktop window",
  async () => {
    const title = "Inspect the incoming shipments at C:/projects/" + "north-loading-yard/".repeat(7);
    const excerpt = "Counted 42 inbound pallets and matched each label to the shipping manifest. ".repeat(2);
    localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
    localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "local"]), "goal");
    bridge.request.mockImplementation(async (op) => {
      if (op === "getHyperAgent") return ok({ database_epoch: "local" });
      if (op === "getHyperObjective") return ok({ id: "goal", title, intent: "active", work_item_count: 1 });
      if (op === "getHyperNotificationPreferences") return ok({ ...defaults, progress_in_conversation: true });
      if (op === "getHyperLatestProgressReport") return ok({ objective_id: "goal", report: { ...source, excerpt } });
      if (op === "listHyperObjectiveInputs") return ok({ items: [{
        id: "follow-up", text: "Which shipment arrived last?", created_at: "2026-12-07T09:00:00Z",
        reply_to: { message_id: "progress-arrival", excerpt: "C:/shipping/" + "north-loading-yard/".repeat(10) },
      }] });
      return ok({ items: [] });
    });
    // Select the compact component tree here. Chromium measures the actual control bounds below.
    const measured = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue(new DOMRect(0, 0, 580, 800));
    let markup: string;
    try {
      const { container } = render(
        <PreferencesProvider>
          <ClientTestContext value={clientContext()}><HyperAgentPage /></ClientTestContext>
        </PreferencesProvider>,
      );
      await screen.findByText(/Counted 42 inbound pallets/);
      for (const name of ["Objective history", "Dispatch settings", "Open activity",
        "Task settings", "Send message"]) {
        screen.getByRole("button", { name }).dataset.measure = name;
      }
      screen.getByRole("button", { name: "Open workspace conversation · Harbor" }).dataset.measure = "Progress";
      const reference = screen.getByRole("button", { name: "Jump to quoted message" });
      reference.dataset.measure = "Quoted message";
      const divider = reference.closest(".message")?.previousElementSibling as HTMLElement;
      divider.dataset.measure = "Timestamp";
      markup = container.innerHTML;
    } finally {
      measured.mockRestore();
    }
    const styles = ["apps/studio/src/styles.css", "apps/studio/src/features/hyperagent/directory.css",
      "apps/studio/src/features/hyperagent/objectives.css", "apps/studio/src/features/hyperagent/coordination-console.css",
      "apps/studio/src/features/hyperagent/conversations.css", "apps/studio/src/features/hyperagent/workspace-activity.css"];
    const links = styles.map(path => `<link rel="stylesheet" href="${pathToFileURL(resolve(path)).href}">`);
    const owner = resolve(".dev/studio-client/tmp/coordination-layout");
    await mkdir(owner, { recursive: true });
    const root = await mkdtemp(join(owner, "case-"));
    try {
      await writeFile(join(root, "page.html"), `<!doctype html><meta charset="utf-8">${links.join("")}
        <div class="app explorer-hidden"><div class="workspace-frame"><main class="main-shell">
        <div class="page-content"><div class="page-body">${markup}</div></div></main></div></div>`);
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      const electron = (await import("electron")).default as unknown as string;
      await promisify(execFile)(electron, [resolve("tests/client/helpers/measure-compact-page.cjs"), root], {
        env, timeout: 18000, windowsHide: true,
      });
      const samples: {
        width: number;
        headingFits: boolean;
        controls: { name: string; left: number; right: number }[];
      }[] = JSON.parse(await readFile(join(root, "bounds.json"), "utf8"));
      expect(samples.map(sample => sample.width)).toEqual([635, 560]);
      for (const { width, controls, headingFits } of samples) {
        expect(controls.map(control => control.name)).toEqual(expect.arrayContaining(["Quoted message", "Timestamp"]));
        expect(controls).toHaveLength(8);
        const clipped = controls.filter(({ left, right }) => left < 0 || right > width || right <= left);
        expect(clipped, `Controls clipped at ${width}px`).toEqual([]);
        expect(headingFits, `The HyperAgent label must stay readable at ${width}px`).toBe(true);
      }
    } finally {
      await rm(root, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
    }
  },
  25000,
);

it("renders visible reminder labels in the selected language as well as the accessible switch names", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  bridge.request.mockImplementation(async (op) =>
    ok(op === "getHyperNotificationPreferences" ? defaults : { items: [] }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <SettingsPage category="General" theme="system" setTheme={vi.fn()} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const group = await screen.findByRole("group", {
    name: "\u534f\u8c03\u63d0\u9192",
  });
  const label =
    "\u5728\u5bfc\u822a\u56fe\u6807\u4e0a\u63d0\u793a\u9636\u6bb5\u6210\u679c";
  expect(within(group).getByText(label)).toBeTruthy();
  expect(within(group).getByRole("switch", { name: label })).toBeTruthy();
  expect(
    within(group).getByText(
      "\u5ba1\u6279\u3001\u5f85\u7b54\u95ee\u9898\u3001\u963b\u585e\u548c\u6700\u7ec8\u4ea4\u4ed8\u59cb\u7ec8\u4fdd\u7559\u672a\u8bfb\u63d0\u9192\u3002",
    ),
  ).toBeTruthy();
});

it("refreshes conversation markers after a local visibility edit even before the event arrives", async () => {
  const { api } = clientContext();
  api.watch("listHyperConversations", { query: { include_activity: true } });
  api.watch("getHyperConversation", { path: { conversation_id: "stock" }, query: { include_activity: true } });
  api.set("getHyperNotificationPreferences", {}, defaults);
  bridge.request.mockResolvedValue(ok({ ...defaults, version: 2, progress_in_conversation: true }));
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  await api.mutate("updateHyperNotificationPreferences", { body: { progress_in_conversation: true } });
  expect(read.mock.calls.map(([op]) => op).sort()).toEqual(["getHyperConversation", "listHyperConversations"]);
});

it("changes only the selected user reminder setting and leaves critical and read state alone", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  let saved = { ...defaults };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperNotificationPreferences") return ok(saved);
    if (op === "updateHyperNotificationPreferences") {
      saved = { ...saved, ...options.body, version: saved.version + 1 };
      return ok(saved);
    }
    return ok({ items: [] });
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <SettingsPage category="General" theme="system" setTheme={vi.fn()} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const stage = await screen.findByRole("switch", {
    name: "Show stage reminders on the navigation icon",
  });
  await waitFor(() => expect(stage.getAttribute("aria-checked")).toBe("true"));
  fireEvent.click(stage);
  await waitFor(() => expect(stage.getAttribute("aria-checked")).toBe("false"));
  const progress = screen.getByRole("switch", {
    name: "Show progress in the objective conversation",
  });
  fireEvent.click(progress);
  await waitFor(() =>
    expect(progress.getAttribute("aria-checked")).toBe("true"),
  );
  const edits = bridge.request.mock.calls.filter(
    ([op]) => op === "updateHyperNotificationPreferences",
  );
  expect(edits.map(([, q]) => [q.headers["If-Match"], q.body])).toEqual([
    ['"1"', { database_epoch: "local", stage_badge: false }],
    ['"2"', { database_epoch: "local", progress_in_conversation: true }],
  ]);
  expect(edits[0][1].headers["Idempotency-Key"]).not.toBe(
    edits[1][1].headers["Idempotency-Key"],
  );
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "markHyperNotificationRead" || op === "updateHyperAgent",
    ),
  ).toBe(false);
});

it("shows stage results in the conversation and links opt-in progress to the workspace", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  localStorage.setItem(
    JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "local"]),
    "goal",
  );
  const client = clientContext();
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "local" });
    if (op === "getHyperNotificationPreferences") return ok(defaults);
    if (op === "getHyperObjective")
      return ok({
        id: "goal",
        title: "Harbor stock",
        intent: "active",
        work_item_count: 1,
      });
    if (op === "listHyperNotifications")
      return ok({
        unread_count: 1,
        reminder_count: 0,
        items: [
          {
            id: "stage",
            purpose: "stage",
            stage_previews: [{ ...source, kind: "message", label: "Stock counted." }],
            objective_id: "goal",
            objective_title: "Harbor stock",
            source_count: 2,
            semantic_revision: 1,
            read_revision: 0,
            state: "recorded",
            published_at: source.created_at,
          },
        ],
      });
    if (op === "getHyperLatestProgressReport")
      return ok({ objective_id: "goal", report: source });
    if (op === "listHyperTaskReports")
      return ok({
        items: [
          { ...source, summary: "Counted pallets. Full original report." },
        ],
      });
    return ok({ items: [] });
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const transcript = within(await screen.findByRole("log"));
  expect(await transcript.findByText("Workspace results")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Coordination notifications" })).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperLatestProgressReport")).toBe(false);
  await act(async () => {
    client.api.set(
      "getHyperNotificationPreferences",
      {},
      { ...defaults, progress_in_conversation: true },
    );
  });
  const log = within(screen.getByRole("log"));
  const reply = (await log.findByText(/Counted pallets/)).closest<HTMLElement>(".message.assistant")!;
  expect(reply.getAttribute("aria-label")).toBe("HyperAgent");
  fireEvent.click(within(reply).getByRole("button", { name: "Open workspace conversation · Harbor" }));
  expect(client.selectSession).toHaveBeenCalledWith("chat", undefined);
  expect(screen.queryByRole("dialog", { name: "Progress report" })).toBeNull();
  await act(async () => {
    client.api.set(
      "getHyperLatestProgressReport",
      { path: { objective_id: "goal" } },
      {
        objective_id: "goal",
        report: {
          ...source,
          id: "report-b",
          digest: "digest-b",
          excerpt: "Checked the bay.",
        },
      },
    );
  });
  expect(log.getByText("Checked the bay.")).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperTaskReports")).toBe(false);
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "markHyperNotificationRead",
    ),
  ).toBe(false);
});
