// @vitest-environment jsdom
import { useRef, useState } from "react";
import { it, expect, afterEach } from "vitest";
import { render, fireEvent, screen, cleanup } from "@testing-library/react";
import { useModalFocus } from "../../apps/studio/src/features/shared/use-modal-focus";
afterEach(cleanup);
function Modal({ close }: { close: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useModalFocus(ref, close);
  return (
    <div ref={ref} role="dialog" aria-modal="true">
      <input aria-label="Name" />
      <button onClick={close}>Done</button>
    </div>
  );
}
it("contains keyboard focus and restores the trigger when Escape closes a modal", () => {
  function App() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(true)}>Open</button>
        {open && <Modal close={() => setOpen(false)} />}
      </>
    );
  }
  render(<App />);
  const trigger = screen.getByText("Open");
  trigger.focus();
  fireEvent.click(trigger);
  expect(document.activeElement).toBe(screen.getByRole("textbox"));
  for (const composition of [{ isComposing: true }, { keyCode: 229 }]) {
    expect(fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape", ...composition })).toBe(true);
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("textbox"));
  }
  screen.getByText("Done").focus();
  fireEvent.keyDown(document, { key: "Tab" });
  expect(document.activeElement).toBe(screen.getByRole("textbox"));
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});
