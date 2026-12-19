import { useCallback, useLayoutEffect, useRef } from "react";

export function useComposerHeight(value: string, mounted = true) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const resize = useCallback((followCaret = false) => {
    const input = ref.current;
    if (!input) return;
    const pane = input.closest<HTMLElement>(".chat-pane");
    const minimum = parseFloat(getComputedStyle(input).minHeight) || 76;
    const maximum = Math.max(
      minimum,
      Math.min(
        280,
        window.innerHeight * 0.35,
        pane?.clientHeight ? pane.clientHeight * 0.4 : Infinity,
      ),
    );
    const scrollTop = input.scrollTop;
    // Measuring a shorter draft must not temporarily expand the transcript. Chromium
    // clamps its scrollTop during that layout, then reports it as a reader scroll.
    const frame = input.clientHeight > minimum ? input.closest<HTMLElement>(".composer") : null;
    const previousMinimum = frame?.style.minHeight ?? "";
    if (frame) frame.style.minHeight = `${frame.getBoundingClientRect().height}px`;
    try {
      input.style.height = "0px";
      input.style.overflowY = "hidden";
      const contentHeight = Math.max(minimum, input.scrollHeight);
      input.style.height = `${Math.min(contentHeight, maximum)}px`;
      input.style.overflowY = contentHeight > maximum ? "auto" : "hidden";
    } finally {
      if (frame) frame.style.minHeight = previousMinimum;
    }
    const caretAtEnd =
      document.activeElement === input &&
      input.selectionStart === input.value.length &&
      input.selectionEnd === input.value.length;
    input.scrollTop =
      followCaret && caretAtEnd
        ? Math.max(0, input.scrollHeight - input.clientHeight)
        : scrollTop;
  }, []);

  useLayoutEffect(() => { if (mounted) resize(true); }, [value, resize, mounted]);
  useLayoutEffect(() => {
    const input = ref.current;
    if (!mounted || !input) return;
    const pane = input.closest<HTMLElement>(".chat-pane");
    let frame = 0,
      disposed = false;
    const schedule = () => {
      if (disposed) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => resize());
    };
    let width = input.clientWidth,
      paneHeight = pane?.clientHeight;
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            // Ignore our own height writes to avoid a ResizeObserver feedback loop.
            if (
              width === input.clientWidth &&
              paneHeight === pane?.clientHeight
            )
              return;
            width = input.clientWidth;
            paneHeight = pane?.clientHeight;
            schedule();
          });
    observer?.observe(input);
    if (pane) observer?.observe(pane);
    const appearance = new MutationObserver(schedule);
    appearance.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["style", "class", "lang"],
    });
    window.addEventListener("resize", schedule);
    const fonts = document.fonts;
    fonts?.addEventListener("loadingdone", schedule);
    void fonts?.ready.then(schedule);
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer?.disconnect();
      appearance.disconnect();
      window.removeEventListener("resize", schedule);
      fonts?.removeEventListener("loadingdone", schedule);
    };
  }, [resize, mounted]);
  return ref;
}
