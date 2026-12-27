// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RunFailureNotice } from "../../apps/studio/src/features/conversation/RunFailureNotice";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { withQuestionAnswers } from "../../packages/client-core/conversation/question-answers";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("localizes repeated operation pauses in the conversation", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <RunFailureNotice run={{
          id: "repeated", status: "paused",
          reason: "The same operation failed repeatedly. Review the most recent result.",
        }} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("alert").textContent).toContain("\u540c\u4e00\u64cd\u4f5c");
});

it("offers explicit checkpoint continuation after cancellation without restarting the task", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const run = {
    id: "cancelled-run",
    status: "cancelled",
    version: 4,
    generation: 1,
    checkpoint_sync: "confirmed",
    checkpoint_ref: { checkpoint_id: "saved" },
  };
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data: operation === "getRun" ? { ...run, version: 5 } : { run_id: run.id },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <RunFailureNotice run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText("Run cancelled")).toBeTruthy();
  expect(screen.queryByText("Run failed")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "View execution details" }),
  ).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Run cancelled");
  expect(screen.queryByRole("button", { name: "Restart task" })).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "Continue from checkpoint" }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "resumeRun",
      expect.objectContaining({
        path: { run_id: run.id },
        body: {
          expected_version: 5,
          expected_generation: 1,
          action: "continue",
          checkpoint_ref: run.checkpoint_ref,
        },
      }),
    ),
  );
});

it("shows a model timeout pause after reload and retains checkpoint recovery", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const reason =
    "The provider request timed out. Check connectivity and retry.";
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <RunFailureNotice
          run={{
            id: "timeout-run",
            status: "paused",
            generation: 1,
            checkpoint_sync: "confirmed",
            checkpoint_ref: { checkpoint_id: "saved" },
            phases: [
              { phase: "execute", generation: 1, status: "failed", reason },
            ],
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("alert").textContent).toContain(reason);
  expect(screen.getByText("Run paused")).toBeTruthy();
  expect(
    screen
      .getByRole("button", { name: "Continue from checkpoint" })
      .hasAttribute("disabled"),
  ).toBe(false);
  expect(screen.queryByRole("button", { name: "Restart task" })).toBeNull();
});

it("prefers the latest run reason over a stale step safeguard", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const reason =
    "The provider request timed out. Check connectivity and retry.";
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <RunFailureNotice
          run={{
            id: "resumed-run",
            status: "paused",
            generation: 1,
            reason,
            phases: [
              {
                phase: "execute",
                generation: 1,
                status: "failed",
                details: {
                  diagnostic: { code: "graph_step_budget_exhausted" },
                },
              },
            ],
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("alert").textContent).toContain(reason);
  expect(screen.queryByText(/execution step safeguard/i)).toBeNull();
});

it("explains a retained step safeguard after reload and continues the same checkpoint", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const run = {
    id: "budget-run",
    turn_id: "turn",
    status: "paused",
    version: 4,
    generation: 1,
    checkpoint_sync: "confirmed",
    checkpoint_ref: { checkpoint_id: "saved" },
    phases: [
      {
        phase: "verify",
        generation: 1,
        status: "failed",
        details: {
          diagnostic: {
            code: "graph_step_budget_exhausted",
            details: { scope: "agent", step_limit: 10000 },
          },
        },
      },
    ],
  };
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data: operation === "getRun" ? { ...run, version: 5 } : { run_id: run.id },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <RunFailureNotice run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText("Run paused")).toBeTruthy();
  expect(screen.getByText(/execution step safeguard/i)).toBeTruthy();
  expect(screen.queryByText("Run failed")).toBeNull();
  expect(screen.queryByRole("button", { name: "Restart task" })).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Continue from checkpoint" }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "resumeRun",
      expect.objectContaining({
        path: { run_id: run.id },
        body: {
          expected_version: 5,
          expected_generation: 1,
          action: "continue",
          checkpoint_ref: run.checkpoint_ref,
        },
      }),
    ),
  );
});

it("continues the original checkpoint and keeps restart as a separate action", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const run = {
    id: "failed-run",
    turn_id: "turn",
    status: "failed",
    version: 4,
    generation: 2,
    checkpoint_sync: "confirmed",
    checkpoint_ref: { checkpoint_id: "saved" },
  };
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data: operation === "getRun" ? { ...run, version: 7 } : { run_id: run.id },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <RunFailureNotice run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const resume = screen.getByRole("button", {
    name: "Continue from checkpoint",
  });
  fireEvent.click(resume);
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "resumeRun",
      expect.objectContaining({
        body: {
          expected_version: 7,
          expected_generation: 2,
          action: "continue",
          checkpoint_ref: run.checkpoint_ref,
        },
      }),
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Restart task" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "retryTurn",
      initial: { retry_of_run_id: "failed-run" },
    }),
  );
});

it("shows accepted answers once before and after the canonical message arrives", () => {
  const questions = [{ id: "question", prompt: "Finish?" }];
  const answer = {
    id: "answer",
    kind: "answer",
    status: "applied",
    question_id: "question",
    input: { content_blocks: [{ type: "text", text: "Finish this version." }] },
  };
  const waiting = withQuestionAnswers([], questions, [answer]);
  expect(waiting).toHaveLength(1);
  expect(waiting[0].role).toBe("user");
  const actual = {
    id: "canonical",
    role: "user",
    source_ids: ["answer"],
    content_blocks: [{ type: "text", text: "Finish this version." }],
  };
  const settled = withQuestionAnswers([actual], questions, [answer]);
  expect(settled).toHaveLength(1);
  expect(settled[0].id).toBe("canonical");
  expect(settled[0].content_blocks).toEqual([
    {
      type: "text",
      text: "Finish this version.",
      data: {
        kind: "question_answer",
        question_id: "question",
        prompt: "Finish?",
      },
    },
  ]);
});
