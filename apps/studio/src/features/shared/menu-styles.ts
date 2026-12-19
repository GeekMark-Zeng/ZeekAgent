export async function copyMenuStyles(
  source: Document,
  target: Document,
  signal: AbortSignal,
) {
  await Promise.all(
    [
      ...source.querySelectorAll<HTMLLinkElement | HTMLStyleElement>(
        'link[rel="stylesheet"], style',
      ),
    ].map((style) => {
      const ready = loadedSheet(style, target);
      if (ready) {
        target.head.append(ready);
        return;
      }
      const copy = style.cloneNode(true) as HTMLLinkElement | HTMLStyleElement;
      if (style.tagName !== "LINK") {
        target.head.append(copy);
        return;
      }
      const link = copy as HTMLLinkElement;
      link.href = (style as HTMLLinkElement).href;
      const pending = styleLoaded(link, signal);
      target.head.append(link);
      return pending;
    }),
  );
}

function loadedSheet(
  style: HTMLLinkElement | HTMLStyleElement,
  target: Document,
) {
  try {
    if (!style.sheet) return null;
    const css = [...style.sheet.cssRules]
      .map((rule) => rule.cssText)
      .join("\n");
    // Inline only self-contained rules. Imported sheets and relative resource
    // references retain their original stylesheet URL for correct resolution.
    if (/@import\b/i.test(css)) return null;
    const urls = [
      ...css.matchAll(/url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*?))\s*\)/gi),
    ];
    if (
      urls.some(
        (match) =>
          !/^(?:[/#]|[a-z][a-z\d+.-]*:)/i.test(
            match[1] ?? match[2] ?? match[3],
          ),
      )
    )
      return null;
    const copy = target.createElement("style");
    copy.media = style.sheet.disabled ? "not all" : style.media;
    copy.textContent = css;
    return copy;
  } catch {
    return null;
  }
}

function styleLoaded(link: HTMLLinkElement, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const finish = (error?: Error) => {
      clearTimeout(timer);
      link.onload = link.onerror = null;
      signal.removeEventListener("abort", abort);
      error ? reject(error) : resolve();
    };
    const abort = () => finish(new DOMException("Menu closed.", "AbortError"));
    const timer = setTimeout(
      () => finish(new Error("The desktop menu styles did not load.")),
      5000,
    );
    link.onload = () => finish();
    link.onerror = () =>
      finish(new Error("The desktop menu styles could not load."));
    signal.addEventListener("abort", abort, { once: true });
    if (signal.aborted) abort();
  });
}
