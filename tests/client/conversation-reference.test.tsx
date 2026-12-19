// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationReference, type TranscriptSource } from "../../apps/studio/src/features/conversation/ConversationReference";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({request: vi.fn()}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {cleanup(); document.body.replaceChildren(); localStorage.clear(); vi.resetAllMocks()});

function show(source: TranscriptSource, cards: string) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({language:"en"}));
  const area = document.createElement("div");
  area.innerHTML = cards;
  document.body.appendChild(area);
  const jump = vi.fn();
  render(<PreferencesProvider><ClientTestContext value={clientContext({selectedSessionId:"original"})}>
    <ConversationReference source={source} area={area} ready revision={1} jumpToMessage={jump} />
  </ClientTestContext></PreferencesProvider>);
  return {area, jump};
}

it("opens the exact instruction anchor on its forwarded bubble without fetching a replacement", () => {
  const { area, jump } = show({
    kind: "message", role: "coordinator", id: "delivery", version: 2, digest: "signed", sessionId: "original",
  }, '<article class="message user" data-message-id="excerpt"><footer><span tabindex="-1" data-message-id="delivery" ' +
    'data-message-role="coordinator" data-message-version="2" data-message-digest="signed"></span></footer></article>');
  expect(jump).toHaveBeenCalledWith("excerpt");
  expect(document.activeElement).toBe(area.querySelector("footer span"));
  expect(bridge.request).not.toHaveBeenCalled();
});

it("focuses just the requested native decision without submitting either approval", () => {
  show({kind:"approval",sessionId:"original",runId:"run",generation:3,id:"second",version:2},
    '<button data-approval-id="first" data-source-run="run" data-source-generation="3" data-source-version="2">First</button>' +
    '<button data-approval-id="second" data-source-run="run" data-source-generation="3" data-source-version="2">Second</button>');
  expect(document.activeElement?.textContent).toBe("Second");
  expect(bridge.request).not.toHaveBeenCalled();
});

it.each([true, false])("checks the version before showing a reply outside the current transcript (%s)", async matches => {
  bridge.request.mockResolvedValue({status:200, headers:{}, data:{
    id:"reply",session_id:"original",role:"assistant",status:"completed",version:matches ? 2 : 3,
    content_digest:"digest",content_blocks:[{block_id:"b",type:"text",text:"Original final answer"}],
  }});
  show({kind:"message",sessionId:"original",runId:"run",generation:3,id:"reply",version:2,digest:"digest"},"");
  await screen.findByText(matches ? "Original final answer" : "The referenced reply is no longer available at this version.");
  await waitFor(() => expect(document.activeElement?.hasAttribute("data-reference-preview")).toBe(true));
  expect(!!screen.queryByText("Original final answer")).toBe(matches);
  expect(bridge.request.mock.calls.map(([op]) => op)).toEqual(["getMessage"]);
});

it.each(["coordinator", "assistant"])("verifies the issuer of an archived instruction (%s)", async (role) => {
  bridge.request.mockResolvedValue({status: 200, headers: {}, data: {
    id: "instruction", session_id: "original", role, status: "completed", version: 2,
    content_digest: "digest", content_blocks: [{block_id: "b", type: "text", text: "Inspect billing only."}],
  }});
  show({kind: "message", role: "coordinator", sessionId: "original", id: "instruction", version: 2, digest: "digest"}, "");
  await screen.findByText(role === "coordinator"
    ? "Inspect billing only." : "The referenced instruction is no longer available at this version.");
  expect(Boolean(screen.queryByText("Inspect billing only."))).toBe(role === "coordinator");
});
