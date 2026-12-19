// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { RunCompletion } from "../../apps/studio/src/features/conversation/RunDuration";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("preserves accumulated completed runtime after removing the composer status banner", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <RunCompletion
        run={{ status: "succeeded", prior_elapsed_ms: 63000, elapsed_ms: 2000 }}
      />
    </PreferencesProvider>,
  );
  expect(screen.getByLabelText("Completed runtime").textContent).toContain(
    "1m 05s",
  );
  expect(screen.getByLabelText("Completed runtime").textContent).toContain(
    "Completed",
  );
});

it.each(["running", "queued", "paused"])(
  "does not invent a final runtime for %s",
  (status) => {
    render(
      <PreferencesProvider>
        <RunCompletion run={{ status, elapsed_ms: 2000 }} />
      </PreferencesProvider>,
    );
    expect(screen.queryByLabelText("Completed runtime")).toBeNull();
  },
);
