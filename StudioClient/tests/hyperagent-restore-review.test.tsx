// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

it.each(["stopped", "new_instruction_allowed"])(
  "shows the compared controls and gates the decision for %s",
  async (reason) => {
    localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
    const goal = {
      id: "lease",
      title: "Deliver the receipt",
      restore_id: "restore-a",
      version: 4,
      intent: reason === "stopped" ? "stopped" : "active",
      review_required: true,
      work_item_count: 1,
    };
    const earlier = {
      workspace_id: "harbor",
      workspace_name: "Harbor",
      outcome: "Verify the receipt",
      workspace_root: "C:/work/harbor",
      intent: "active",
      run_count: 0,
      succeeded_operations: 0,
    };
    const recent = {
      ...earlier,
      run_count: reason === "stopped" ? 1 : 0,
      run_status: "succeeded",
      succeeded_operations: reason === "stopped" ? 3 : 0,
    };
    const reply = (data: unknown) => ({ status: 200, headers: {}, data });
    bridge.request.mockImplementation(async (operation, options) => {
      if (operation === "getHyperAgent") return reply({ database_epoch: "epoch" });
      if (operation === "listHyperObjectives") return reply({ items: [goal] });
      if (operation === "getHyperObjective") return reply(goal);
      if (operation === "getHyperRestoreReview")
        return reply({
          objective_id: goal.id,
          database_epoch: "epoch",
          restore_id: "restore-a",
          review_digest: "proof",
          restored_at: "2026-11-22T10:00:00Z",
          eligibility: reason,
          comparison: "matched",
          backup_intent: "active",
          last_known_intent: goal.intent,
          task_count: 1,
          items: [
            {
              task_id: "task",
              backup: earlier,
              last_known: recent,
              file_count: reason === "stopped" ? 1 : 0,
              reason: reason === "stopped" ? "execution_recorded" : reason,
            },
          ],
        });
      if (operation === "listHyperRestoreFiles") {
        expect(options.path).toEqual({ objective_id: "lease", task_id: "task" });
        return reply({
          items: [
            {
              id: "file-a",
              path: "receipt.txt",
              backup: null,
              last_known: { digest: "sha256:abcd", receipt_id: "operation-a" },
              ...(options.query.file_id === "file-a" && { current_state: "changed" }),
            },
          ],
        });
      }
      if (operation === "resumeHyperObjective") {
        expect(options).toMatchObject({
          path: { objective_id: goal.id },
          headers: { "If-Match": '"4"' },
          body: {
            database_epoch: "epoch",
            restore_review: {
              restore_id: "restore-a",
              review_digest: "proof",
              remaining_instruction: "Verify the seal only.",
            },
          },
        });
        expect(options.headers["Idempotency-Key"]).toBeTruthy();
        return reply({ ...goal, review_required: false, version: 5 });
      }
      return reply({ items: [] });
    });
    render(
      <PreferencesProvider>
        <ClientTestContext value={clientContext()}>
          <HyperAgentPage />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
    fireEvent.click(await screen.findByRole("button", { name: /Deliver the receipt/ }));
    expect(bridge.request.mock.calls.some(([op]) => op === "getHyperRestoreReview")).toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: "Review restored work" }));
    fireEvent.click(await screen.findByRole("button", { name: /Harbor.*Verify the receipt/ }));
    expect(await screen.findByText("C:/work/harbor")).toBeTruthy();
    expect(screen.getAllByText("Before restore").length).toBeGreaterThan(0);
    if (reason === "stopped") {
      expect(screen.getByText("3 successful operations")).toBeTruthy();
      expect(bridge.request.mock.calls.some(([op]) => op === "listHyperRestoreFiles")).toBe(false);
      fireEvent.click(screen.getByRole("button", { name: /Recorded files/ }));
      expect(await screen.findByText("receipt.txt")).toBeTruthy();
      expect(
        bridge.request.mock.calls.some(
          ([op, opts]) => op === "listHyperRestoreFiles" && opts.query?.file_id,
        ),
      ).toBe(false);
      fireEvent.click(screen.getByRole("button", { name: "Check current file" }));
      expect(await screen.findByText("Changed since the recorded version")).toBeTruthy();
      expect(screen.queryByRole("textbox", { name: "Remaining work" })).toBeNull();
      expect(bridge.request.mock.calls.some(([op]) => op === "resumeHyperObjective")).toBe(false);
      return;
    }
    const confirm = screen.getByRole("button", {
      name: "Continue with this instruction",
    }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox", { name: "Remaining work" }), {
      target: { value: "Verify the seal only." },
    });
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(bridge.request.mock.calls.filter(([op]) => op === "resumeHyperObjective")).toHaveLength(1),
    );
  },
);
