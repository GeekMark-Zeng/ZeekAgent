// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";
import { useClient } from "../../apps/studio/src/state/client-context";

vi.mock("../../packages/desktop-bridge/channel-client", async (original) => ({
  ...(await original<typeof import("../../packages/desktop-bridge/channel-client")>()),
  desktopAvailable: () => false,
}));
afterEach(cleanup);

function State() {
  const client = useClient();
  return (
    <>
      <output aria-label="Draft identity">{client.draftKey}</output>
      <output aria-label="Selection">{`${client.page}:${client.workspaceId}:${client.selectedSessionId}`}</output>
      <button
        onClick={() => {
          client.selectSession("previous");
          client.navigate("settings");
        }}
      >
        Open history
      </button>
      <button onClick={() => client.startSessionDraft("w1")}>
        Start draft
      </button>
    </>
  );
}

it("starts a fresh draft each time without creating or replaying a server session", () => {
  render(
    <ClientProvider>
      <State />
    </ClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Open history" }));
  expect(screen.getByLabelText("Selection").textContent).toBe(
    "settings::previous",
  );
  const first = screen.getByLabelText("Draft identity").textContent;
  fireEvent.click(screen.getByRole("button", { name: "Start draft" }));
  expect(screen.getByLabelText("Selection").textContent).toBe("sessions:w1:");
  const second = screen.getByLabelText("Draft identity").textContent;
  expect(second).not.toBe(first);
  fireEvent.click(screen.getByRole("button", { name: "Start draft" }));
  expect(screen.getByLabelText("Draft identity").textContent).not.toBe(second);
});
