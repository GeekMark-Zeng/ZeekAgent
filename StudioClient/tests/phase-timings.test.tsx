// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { PreferencesProvider } from "../src/preferences";
import { PhaseTimings } from "../src/features/conversation/PhaseTimings";
import type { RecordValue } from "../src/state/records";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function setup(phases: RecordValue[], status = "succeeded") {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return render(
    <PreferencesProvider>
      <PhaseTimings run={{ generation: 2, status, phases }} />
    </PreferencesProvider>,
  );
}

const phase = {
  phase: "verify",
  generation: 2,
  iteration: 0,
  status: "completed",
  details: {
    timing: {
      format: "zeek.phase-timing/1",
      start_observed: true,
      wall_ms: 10000,
      model_ms: 5000,
      tool_ms: 4000,
      unattributed_ms: 4000,
      overlap_ms: 3000,
      model_calls: 2,
      tool_calls: 1,
    },
  },
};

it("shows persisted wall and overlapping attempt durations without a fabricated total", () => {
  setup([phase]);
  const row = screen.getByText("Verification").closest("tr")!;
  expect(within(row).getByText("10.0 s")).toBeTruthy();
  expect(within(row).getByText("5.0 s / 2")).toBeTruthy();
  expect(within(row).getByText("4.0 s / 1")).toBeTruthy();
  expect(
    screen.getByText(/Parallel model and tool times overlap/),
  ).toBeTruthy();
});

it("does not present another generation's measurements as current timings", () => {
  setup([{ ...phase, generation: 1 }]);
  expect(screen.queryByText("Stage timings")).toBeNull();
});

it("leaves an unobserved phase duration unknown rather than displaying a false zero", () => {
  setup([
    {
      ...phase,
      details: {
        timing: {
          format: "zeek.phase-timing/1",
          start_observed: false,
          wall_ms: 0,
        },
      },
    },
  ]);
  expect(screen.queryByText("0 ms")).toBeNull();
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
});

it("does not show a historical unfinished phase as running after its run failed", () => {
  setup(
    [
      {
        ...phase,
        status: "started",
        details: {
          timing: {
            format: "zeek.phase-timing/1",
            start_observed: true,
          },
        },
      },
    ],
    "failed",
  );
  expect(screen.queryByText("In progress")).toBeNull();
  expect(screen.getByText("Interrupted")).toBeTruthy();
});

it("uses the service repair number without counting the first repair as the second", () => {
  setup([{ ...phase, phase: "fix", iteration: 1 }]);
  expect(screen.getByText("Repair 1")).toBeTruthy();
  expect(screen.queryByText("Repair 2")).toBeNull();
});
