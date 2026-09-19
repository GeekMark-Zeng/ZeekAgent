// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ChangesPanel } from "../src/features/changes/ChangesPanel";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";

const state = vi.hoisted(() => ({ mode: "workspace" }));
vi.mock("../src/state/queries", () => ({
  useQuery: (operation: string) => ({
    loaded: true,
    row:
      operation === "getWorkingCopy"
        ? { status: "ready", storage_mode: state.mode, root_path: "C:/project" }
        : { file_count: 0 },
    rows: [],
  }),
}));
afterEach(cleanup);

function show(mode: string) {
  state.mode = mode;
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ChangesPanel session={{ id: "session", working_copy_id: "binding" }} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("shows direct workspace changes without an apply or review step", () => {
  show("workspace");
  expect(
    screen.getByText("Files are saved directly to the workspace."),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Review changes" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Apply accepted files" }),
  ).toBeNull();
  expect(
    screen.getAllByRole("button", { name: "Capture changes" }).length,
  ).toBeGreaterThan(0);
});

it("keeps historical file recovery available", () => {
  show("managed");
  expect(screen.getByText("Historical task files")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Review changes" })).toBeTruthy();
});
