import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, test } from "node:test";
import { JSDOM } from "jsdom";
import { createServer } from "vite";
import { initialGoal } from "../src/coordination.mjs";

let dom, vite, React, createRoot, root, Conversation, copy;
before(async () => {
  dom = new JSDOM("<main class='chat-pane'></main>", { url: "http://localhost/", pretendToBeVisual: true });
  for (const name of ["window", "document", "navigator", "HTMLElement", "MutationObserver", "getComputedStyle"]) {
    Object.defineProperty(globalThis, name, { configurable: true, value: dom.window[name] });
  }
  globalThis.requestAnimationFrame = dom.window.requestAnimationFrame.bind(dom.window);
  globalThis.cancelAnimationFrame = dom.window.cancelAnimationFrame.bind(dom.window);
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  React = await import("react");
  ({ createRoot } = await import("react-dom/client"));
  vite = await createServer({ server: { middlewareMode: true, hmr: false, watch: null }, logLevel: "silent" });
  ({ Conversation } = await vite.ssrLoadModule("/src/Conversation.jsx"));
  ({ copy } = await vite.ssrLoadModule("/src/content.js"));
});
beforeEach(() => {
  root = createRoot(document.querySelector("main"));
});
afterEach(async () => {
  await React.act(() => root.unmount());
});
after(async () => {
  await vite?.close();
  dom?.window.close();
});

async function renderConversation(draft = "") {
  function Demo() {
    const [model, setModel] = React.useState("default");
    return React.createElement(Conversation, {
      goal: initialGoal(),
      inputRef: React.useRef(null),
      draft,
      model,
      setModel,
      onSend: () => {},
      setDraft: () => {},
    });
  }
  await React.act(() => root.render(React.createElement(Demo)));
}
const triggerFor = (label) =>
  [...document.querySelectorAll("button")].find((b) => b.getAttribute("aria-label") === label);
const click = (element) =>
  React.act(async () => {
    element.click();
  });
const press = (element, key) =>
  React.act(() =>
    element.dispatchEvent(new dom.window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })),
  );

test("searching the model menu by provider selects the matching binding and Escape restores the trigger focus", async () => {
  await renderConversation();
  const trigger = triggerFor(copy.coordinatorModel);
  assert.ok(trigger, "The coordination model opens a searchable menu");
  await click(trigger);
  const search = document.querySelector('input[type="search"]');
  assert.equal(document.activeElement, search);
  await React.act(() => {
    const inputValue = Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, "value").set;
    inputValue.call(search, copy.models.bindings["cloud/deepseek"].provider);
    search.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
  });
  assert.equal(document.querySelectorAll('[role="option"]').length, 1);
  await press(search, "ArrowDown");
  const option = document.activeElement;
  assert.equal(option.textContent, copy.models.bindings["cloud/deepseek"].name);
  await click(option);
  assert.equal(option.getAttribute("aria-selected"), "true");
  assert.ok(trigger.textContent.includes(copy.models.bindings["cloud/deepseek"].name));
  await press(option, "Escape");
  assert.equal(document.querySelector('[role="listbox"]'), null);
  assert.equal(document.activeElement, trigger);
});

test("the model menu aligns with its trigger and stays inside a narrow viewport", async () => {
  await renderConversation();
  const trigger = triggerFor(copy.coordinatorModel);
  const viewportWidth = window.innerWidth;
  try {
    for (const [width, left, expectedLeft] of [
      [1280, 600, 600],
      [390, 245, 122],
    ]) {
      window.innerWidth = width;
      trigger.getBoundingClientRect = () => ({ top: 600, bottom: 629, left, right: left + 100 });
      await click(trigger);
      const list = document.querySelector('[role="listbox"]');
      assert.equal(parseFloat(list.parentElement.style.left), expectedLeft);
      assert.equal(parseFloat(list.parentElement.style.width), 260);
      await press(document.activeElement, "Escape");
    }
  } finally {
    window.innerWidth = viewportWidth;
  }
});

test("the user's message footer copies the original message and reports success", async () => {
  let written;
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: {
      writeText: async (text) => {
        written = text;
      },
    },
  });
  await renderConversation();
  const action = triggerFor(copy.copyMessage);
  assert.ok(action, "The user message has an accessible copy control");
  await click(action);
  assert.equal(written, copy.releaseRequest);
  assert.ok(action.parentElement.textContent.includes(copy.messageCopied));
});

test("a multi-line draft grows within the panel limit and shrinks when replaced by a short draft", async () => {
  let contentHeight = 360;
  const proto = dom.window.HTMLTextAreaElement.prototype;
  Object.defineProperty(proto, "scrollHeight", { configurable: true, get: () => contentHeight });
  try {
    const inputRef = React.createRef();
    const draw = (value) =>
      React.act(() =>
        root.render(
          React.createElement(Conversation, {
            goal: initialGoal(),
            draft: value,
            inputRef,
            model: "default",
            setModel() {},
            setDraft() {},
            onSend() {},
          }),
        ),
      );
    await draw(Array(25).fill("Verify a callback").join("\n"));
    const input = inputRef.current;
    assert.equal(input.style.overflowY, "auto");
    assert.ok(parseFloat(input.style.height) <= Math.min(280, window.innerHeight * 0.35));
    contentHeight = 74;
    await draw("Short instruction");
    assert.equal(input.style.overflowY, "hidden");
    assert.ok(parseFloat(input.style.height) <= 76);
  } finally {
    delete proto.scrollHeight;
  }
});

test("the history rail jumps to the chosen user request and can return to the latest reply", async () => {
  const goal = initialGoal();
  goal.messages.push({ id: 4, kind: "user", text: "Check the next version", time: "14:38" });
  await React.act(() =>
    root.render(
      React.createElement(Conversation, {
        goal,
        draft: "",
        model: "default",
        inputRef: React.createRef(),
        setModel() {},
        setDraft() {},
        onSend() {},
      }),
    ),
  );
  const history = document.querySelector('[role="region"]');
  const nav = document.querySelector("nav[aria-label]");
  assert.ok(history && nav, "Navigable history is exposed separately from the fixed composer");
  Object.defineProperties(history, { scrollHeight: { value: 1000 }, clientHeight: { value: 150 } });
  const second = [...document.querySelectorAll("article")].find((article) =>
    article.textContent.includes("Check the next version"),
  );
  second.getBoundingClientRect = () => ({ top: 425 });
  const jump = [...nav.querySelectorAll("button")].find((button) =>
    button.getAttribute("aria-label").includes("Check the next version"),
  );
  await click(jump);
  assert.ok(history.scrollTop >= 400 && history.scrollTop <= 425);
  await click(triggerFor(copy.jumpLatest));
  assert.ok(history.scrollTop >= 850);
});
