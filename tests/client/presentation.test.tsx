import coreTranslations from "../../packages/design-system/locales/core.zh.json";
// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Localized, localizeTree, translate } from "../../packages/design-system/i18n";
import { PreferencesProvider, usePreferences } from "../../apps/studio/src/preferences";
import { normalizePreferences } from "../../packages/client-core/settings/preferences-model";
import { TooltipLayer } from "../../apps/studio/src/TooltipLayer";
import { MarkdownMessage } from "../../apps/studio/src/MarkdownMessage";
import { codeExamples, highlightCode } from "../../apps/studio/src/code-format";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
  localStorage.clear();
});

describe("Localization and appearance", () => {
  it("translates labels without changing native select values", () => {
    const html = renderToStaticMarkup(
      <>
        {localizeTree(
          <label>
            Workspace
            <select defaultValue="Settings">
              <option>Settings</option>
              <option>Sessions</option>
            </select>
          </label>,
          "zh-CN",
        )}
      </>,
    );
    expect(html).toContain(coreTranslations.Workspace);
    expect(html).toContain('value="Settings" selected=""');
    expect(html).toContain(coreTranslations.Settings);
  });
  it("preserves code and explicitly marked user content", () => {
    const html = renderToStaticMarkup(
      <>
        {localizeTree(
          <div>
            <code>Settings</code>
            <p translate="no">Save changes</p>
            <button>Save changes</button>
          </div>,
          "zh-CN",
        )}
      </>,
    );
    expect(html).toContain("<code>Settings</code>");
    expect(html).toContain(">Save changes</p>");
    expect(html).toContain(`>${coreTranslations["Save changes"]}</button>`);
  });
  it("translates textarea prompts while preserving its editable value", () => {
    const html = renderToStaticMarkup(
      <>
        {localizeTree(
          <textarea
            aria-label="Message"
            placeholder="Ask a follow-up or steer the task…"
            defaultValue="My draft"
          />,
          "zh-CN",
        )}
      </>,
    );
    expect(html).toContain(`aria-label="${coreTranslations.Message}"`);
    expect(html).toContain(
      `placeholder="${coreTranslations["Ask a follow-up or steer the task…"]}"`,
    );
    expect(html).toContain(">My draft</textarea>");
  });
  it("formats dynamic model labels and leaves English unchanged", () => {
    expect(translate("3 configured models", "zh-CN")).toBe(
      coreTranslations["{1} configured models"].replace("{1}", "3"),
    );
    expect(translate("Edit GPT-5.2", "en")).toBe("Edit GPT-5.2");
  });
  it("saves independent language and font preferences without clearing the others", () => {
    function Controls() {
      const { preferences, updatePreferences } = usePreferences();
      return (
        <>
          <output>
            {preferences.language}/{preferences.uiFont}/{preferences.codeFont}
          </output>
          <button
            onClick={() =>
              updatePreferences({ language: "en", uiFont: "inter" })
            }
          >
            Language
          </button>
          <button onClick={() => updatePreferences({ codeFont: "fira" })}>
            Code font
          </button>
          <Localized>
            <span>Settings</span>
          </Localized>
        </>
      );
    }
    render(
      <PreferencesProvider>
        <Controls />
      </PreferencesProvider>,
    );
    fireEvent.click(screen.getByText("Language"));
    fireEvent.click(screen.getByText("Code font"));
    expect(screen.getByText("en/inter/fira")).toBeTruthy();
    expect(JSON.parse(localStorage.getItem("zeek-studio-appearance")!)).toEqual(
      {
        language: "en",
        uiFont: "inter",
        codeFont: "fira",
        uiFontSize: 14,
        darkPalette: "studio",
        lightPalette: "studio",
      },
    );
    expect(
      document.documentElement.style.getPropertyValue("--code-font"),
    ).toContain("Fira Code");
    expect(screen.getByText("Settings")).toBeTruthy();
  });
  it("falls back per mode for unrecognized saved palettes", () => {
    expect(normalizePreferences({ darkPalette: "toString", lightPalette: "iris" } as never)).toMatchObject({
      darkPalette: "studio",
      lightPalette: "iris",
    });
  });

  it("rejects unknown font identifiers from persisted preferences", () => {
    expect(
      normalizePreferences({
        uiFont: "not-a-font",
        codeFont: "invalid",
      } as never),
    ).toEqual({
      language: "zh-CN",
      uiFont: "system",
      codeFont: "jetbrains",
      uiFontSize: 14,
      darkPalette: "studio",
      lightPalette: "studio",
    });
  });
});

describe("Markdown and code rendering", () => {
  const label = "\u4ecd\u6709\u9a8c\u8bc1\u7f3a\u53e3\uff1a";
  const note = "\u672a\u5b9e\u6d4b";
  const phrase = `**${label}**${note}`;
  it("renders strong labels ending in CJK punctuation immediately before Han text", () => {
    const html = renderToStaticMarkup(<MarkdownMessage text={phrase} streaming />);
    expect(html).toContain(`<strong>${label}</strong>${note}`);
  });
  it("keeps compact audit labels and threshold values readable inside list items", () => {
    const { container } = render(<MarkdownMessage
      text={"- **\u9884\u671f\uff1a**3 \u884c\n- \u9519\u8bef\u7387**\u9ad8\u4e8e 1%**\u65f6\u56de\u9000"} />);
    expect(Array.from(container.querySelectorAll("li strong"), node => node.textContent))
      .toEqual(["\u9884\u671f\uff1a", "\u9ad8\u4e8e 1%"]);
  });
  it("keeps escaped markers, code and links intact alongside a strong label", () => {
    const literal = phrase.replaceAll("*", "\\*");
    const text = [
      [phrase, literal, "`" + phrase + "`"].join(" "),
      "```text\n" + phrase + "\n```",
      `[${phrase}](javascript:alert(1))`,
    ].join("\n\n");
    const { container } = render(<MarkdownMessage text={text} />);
    expect(container.querySelectorAll("strong")).toHaveLength(1);
    expect(container.querySelector("p")?.textContent).toBe(`${label}${note} ${phrase} ${phrase}`);
    expect(Array.from(container.querySelectorAll("code"), node => node.textContent)).toEqual([phrase, phrase]);
    expect(container.querySelector("a")?.textContent).toBe(phrase);
    expect(container.querySelector("a")?.getAttribute("href")).toBe("");
  });
  it("renders headings, tables, task lists, and fenced code", () => {
    const html = renderToStaticMarkup(
      <MarkdownMessage
        text={
          "## Result\n\n| Item | Status |\n| --- | --- |\n| API | Passed |\n\n- [x] Verified\n\n```rust\nfn answer() -> u32 { 42 }\n```"
        }
      />,
    );
    expect(html).toContain("<h2>Result</h2>");
    expect(html).toContain("<table>");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("language-rust");
    expect(html).toContain("hljs-keyword");
  });
  it("keeps incomplete streamed fences readable without changing source text", () => {
    const partial = '```typescript\nconst value = "pending';
    const html = renderToStaticMarkup(
      <MarkdownMessage text={partial} streaming />,
    );
    expect(html).toContain("language-typescript");
    expect(html).toContain("pending");
    expect(html).toContain("stream-caret");
    expect(partial).toBe('```typescript\nconst value = "pending');
  });
  it.each([
    "typescript",
    "javascript",
    "rust",
    "csharp",
    "sql",
    "json",
    "yaml",
    "bash",
  ])("highlights %s code using language tokens", (language) => {
    expect(highlightCode(codeExamples[language], language)).toMatch(
      /class="hljs-/,
    );
  });
  it("escapes unknown code and does not render executable HTML or links", () => {
    expect(highlightCode("<script>alert(1)</script>", "unknown")).toContain(
      "&lt;script&gt;",
    );
    const html = renderToStaticMarkup(
      <MarkdownMessage
        text={"<script>alert(1)</script>\n\n[unsafe](javascript:alert(1))"}
      />,
    );
    expect(html).not.toContain("<script");
    expect(html).not.toContain('href="javascript:');
  });
});

describe("Delayed action tooltips", () => {
  function showPositionedTooltip(anchor: DOMRect, size: DOMRect, rail = false) {
    vi.useFakeTimers();
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        return this.getAttribute("role") === "tooltip" ? size : anchor;
      },
    );
    render(
      <>
        <nav className={rail ? "rail" : undefined}>
          <button data-tooltip="Activity">Activity</button>
        </nav>
        <TooltipLayer />
      </>,
    );
    fireEvent.pointerOver(screen.getByRole("button"));
    act(() => vi.advanceTimersByTime(1000));
    return screen.getByRole("tooltip");
  }
  it("places rail tooltips six pixels beside the button and vertically centered", () => {
    const tip = showPositionedTooltip(
      new DOMRect(0, 230, 64, 58),
      new DOMRect(0, 0, 64, 34),
      true,
    );
    expect(tip.style.left).toBe("70px");
    expect(tip.style.top).toBe("242px");
  });
  it("keeps short tooltips near left-edge toolbar buttons using their actual width", () => {
    const tip = showPositionedTooltip(
      new DOMRect(8, 8, 32, 32),
      new DOMRect(0, 0, 48, 34),
    );
    expect(tip.style.left).toBe("8px");
    expect(tip.style.top).toBe("46px");
  });
  it("flips above bottom controls and keeps the measured tooltip inside the right edge", () => {
    const tip = showPositionedTooltip(
      new DOMRect(window.innerWidth - 40, window.innerHeight - 40, 32, 32),
      new DOMRect(0, 0, 128, 34),
    );
    expect(tip.style.left).toBe(`${window.innerWidth - 136}px`);
    expect(tip.style.top).toBe(`${window.innerHeight - 80}px`);
  });
  it("waits one second on hover and closes when the pointer leaves", () => {
    vi.useFakeTimers();
    render(
      <>
        <button data-tooltip="Copy code">Copy</button>
        <TooltipLayer />
      </>,
    );
    const button = screen.getByText("Copy");
    fireEvent.pointerOver(button);
    act(() => vi.advanceTimersByTime(999));
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByRole("tooltip").textContent).toBe("Copy code");
    fireEvent.pointerOut(button);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("cancels a brief hover and supports keyboard focus and Escape", () => {
    vi.useFakeTimers();
    render(
      <>
        <button data-tooltip="Settings">Open</button>
        <TooltipLayer />
      </>,
    );
    const button = screen.getByText("Open");
    fireEvent.pointerOver(button);
    act(() => vi.advanceTimersByTime(300));
    fireEvent.pointerOut(button);
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.focusIn(button);
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.getByRole("tooltip").textContent).toBe("Settings");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});
