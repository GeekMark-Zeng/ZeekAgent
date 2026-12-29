// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MarkdownMessage } from "../../apps/studio/src/MarkdownMessage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

it("does not submit a composer form when copying a Markdown code sample", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const submit = vi.fn();
  render(
    <PreferencesProvider>
      <form onSubmit={event => { event.preventDefault(); submit(); }}>
        <MarkdownMessage text={"~~~js\nconst amount = 25;\n~~~"} inertLinks />
      </form>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
  expect(submit).not.toHaveBeenCalled();
});

it.each(["constructor", "__proto__"])("renders an unknown %s fence as plain code", language => {
  const { container } = render(<MarkdownMessage text={`~~~${language}\n<draft>\n~~~`} />);
  expect(container.querySelector("code.language-plaintext")?.textContent).toBe("<draft>");
});

it("keeps HTML examples visible as plain text without mounting their elements in a draft", () => {
  const snippet = '<form><img src="https://example.org/demo" onerror="oops()"><button>Pay</button></form>';
  const { container } = render(<MarkdownMessage text={snippet} userInput inertLinks />);
  expect(container.querySelector(".markdown-body")?.textContent).toContain(snippet);
  expect(container.querySelector("img, form, button")).toBeNull();
});

it("keeps Windows drive and share separators visible next to formatted draft text", () => {
  const paths = String.raw`C:\repo\.ledger\invoice_04.txt and \\server\inbox\_pending`;
  const { container } = render(<MarkdownMessage text={`**Check** ${paths}`} userInput inertLinks />);
  expect(container.querySelector("strong")?.textContent).toBe("Check");
  expect(container.querySelector("p")?.textContent).toBe("Check " + paths);
});

it("still honors intentional Markdown escapes outside a pasted path", () => {
  const draft = String.raw`Check C:\repo\src and show \*literal\*.`;
  const { container } = render(<MarkdownMessage text={draft} userInput />);
  expect(container.querySelector("p")?.textContent).toBe(String.raw`Check C:\repo\src and show *literal*.`);
});
