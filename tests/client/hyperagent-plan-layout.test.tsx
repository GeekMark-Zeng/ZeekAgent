// @vitest-environment jsdom
import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { translate } from "../../packages/design-system/i18n";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); });

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "fits the assignment to its activity pane and keeps chat replies compact",
  async () => {
    const outcome = "Review harbor-ledger/README.md and core.js for how amounts are stored, duplicate IDs are " +
      "imported and invalid records are handled, then compare the documentation with the implementation.";
    const planning = { status: "proposed", input_revision: 1, summary: "Review the harbor ledger." };
    const target = { id: "target", state: "registered", outcome, work_item_id: "audit", instruction_received: true,
      objective_id: "release", input_revision: 1, source_input_id: "source",
      workspace: { id: "ledger", name: "ZeekTest" } };
    localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
    localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), "release");
    bridge.request.mockImplementation(async (op: string) => {
      const responses: Record<string, unknown> = {
        getHyperAgent: { database_epoch: "db", enabled: true },
        getHyperObjective: { id: "release", title: "Ledger review", intent: "active", input_revision: 1,
          conversation_id: "current", work_item_count: 1, planning },
        getHyperConversation: { id: "current", objective_count: 1, latest_objective_id: "release" },
        listHyperConversationTurns: { items: [
          { id: "ack", objective_id: "release", status: "reply", text: "Are you ready?", reply: "Ready." },
          { id: "dispatch", objective_id: "release", status: "delegated", text: outcome, input_id: "source", planning },
        ] },
        listHyperObjectiveInputs: { items: [
          { id: "source", issuer_kind: "user", text: outcome, input_revision: 1, planning },
        ] },
        listHyperTargetResolutions: { items: [target] },
        listHyperRequirements: { items: [{ source_input_id: "source", owner_task_id: "audit",
          text: "Report the handoff decision with evidence from both files." }] },
      };
      return { status: 200, headers: {}, data: responses[op] ?? { items: [] } };
    });
    render(
      <PreferencesProvider>
        <ClientTestContext value={clientContext()}><HyperAgentPage /></ClientTestContext>
      </PreferencesProvider>,
    );
    const log = (await screen.findByText("Ready.")).closest<HTMLElement>('[role="log"]')!;
    await within(log).findByText(outcome);
    expect(within(log).queryByText(planning.summary)).toBeNull();
    const label = (name: string) => translate(name, "zh-CN");
    const activity = await screen.findByRole("complementary", { name: label("Activity") });
    fireEvent.click(within(activity).getByText(label("Manage objective"), { selector: "summary" }));
    fireEvent.click(await within(activity).findByText(label("Decision records"), { selector: "summary" }));
    await within(activity).findByText("Report the handoff decision with evidence from both files.");
    const pane = log.closest(".hyper-dialogue")!;
    const styles = ["styles.css", "features/conversation/conversation-navigation.css",
      ...["objectives", "coordination-console", "coordination-review", "workspace-activity"]
        .map(name => `features/hyperagent/${name}.css`)];
    const links = styles.map(path => `<link rel="stylesheet" href="${pathToFileURL(resolve("apps/studio/src", path)).href}">`);
    const parent = resolve(".dev/studio-client/tmp/assignment-layout");
    await mkdir(parent, { recursive: true });
    const root = await mkdtemp(join(parent, "case-"));
    try {
      const html = `<!doctype html><meta charset="utf-8">${links.join("")}${activity.outerHTML}${pane.outerHTML}`;
      await writeFile(join(root, "page.html"), html);
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      const electron = (await import("electron")).default as unknown as string;
      await promisify(execFile)(electron, [resolve("tests/client/helpers/measure-assignment.cjs"), root],
        { env, windowsHide: true, timeout: 18000 });
      const samples: {
        pane: number; available: number; bubble: number; panel: number; innerWidth: number;
        short: number; overflow: number; sameHeaderRow: boolean;
      }[] = JSON.parse(await readFile(join(root, "bounds.json"), "utf8"));
      expect(samples.map(sample => sample.pane)).toEqual([360, 600, 960]);
      for (const sample of samples) {
        expect(sample.bubble, JSON.stringify(samples)).toBeCloseTo(sample.available, 0);
        expect(sample.panel).toBeCloseTo(sample.innerWidth, 0);
        expect(sample.short).toBeGreaterThan(0);
        expect(sample.short).toBeLessThan(sample.available / 2);
        expect(sample.overflow).toBeLessThanOrEqual(1);
        expect(sample.sameHeaderRow, `Header wraps at ${sample.pane}px`).toBe(true);
      }
    } finally {
      await rm(root, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
    }
  }, 25000);
