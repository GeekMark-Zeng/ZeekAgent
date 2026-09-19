// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { RunActivity } from "../src/features/conversation/RunActivity";
import { PreferencesProvider } from "../src/preferences";
afterEach(() => {
  cleanup();
  localStorage.clear();
});
it("shows thinking during reasoning and removes it when the run completes", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const messages = [
    {
      turn_id: "turn",
      status: "streaming",
      content_blocks: [{ type: "reasoning" }],
    },
  ];
  const { rerender } = render(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "running", turn_id: "turn" }}
        messages={messages}
      />
    </PreferencesProvider>,
  );
  expect(screen.getByRole("status").textContent).toContain("Agent is running");
  expect(screen.getByText("Thinking...")).toBeTruthy();
  rerender(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "succeeded", turn_id: "turn" }}
        messages={messages}
      />
    </PreferencesProvider>,
  );
  expect(screen.queryByRole("status")).toBeNull();
});
it("distinguishes approval waiting from active thinking and earlier turns", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <RunActivity
        run={{ status: "waiting_approval", turn_id: "turn" }}
        messages={[
          {
            turn_id: "old",
            status: "streaming",
            content_blocks: [{ type: "reasoning" }],
          },
        ]}
      />
    </PreferencesProvider>,
  );
  expect(screen.getByRole("status").textContent).toContain(
    "Waiting for approval",
  );
  expect(screen.queryByText("Thinking...")).toBeNull();
});

it.each(["disconnected", "failed", "reconnecting", "recovering"])(
  "reports unavailable updates instead of running certainty when %s",
  (streamState) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    render(
      <PreferencesProvider>
        <RunActivity
          run={{ status: "running", turn_id: "turn" }}
          messages={[
            {
              turn_id: "turn",
              status: "streaming",
              content_blocks: [{ type: "reasoning" }],
            },
          ]}
          streamState={streamState}
        />
      </PreferencesProvider>,
    );
    expect(screen.getByRole("status").textContent).toBe(
      ["disconnected", "failed"].includes(streamState)
        ? "Run updates unavailable"
        : "Reconnecting to run updates",
    );
    expect(screen.queryByText("Agent is running")).toBeNull();
    expect(screen.queryByText("Thinking...")).toBeNull();
  },
);
