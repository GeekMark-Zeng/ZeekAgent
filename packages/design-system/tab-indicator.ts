// The highlight belongs to the scrollable strip, so it moves with its labels.
// Use a pseudo-element to keep Dockview's child indexes and drag targets intact.
const selected = ':scope > :is([aria-selected="true"], [aria-pressed="true"], [data-tab-selected], .dv-active-tab)';

export function bindTabIndicator(strip: HTMLElement | null) {
  if (!strip || typeof ResizeObserver === "undefined") return;
  let previous: Element | null = null;
  let lastBox = "";
  const place = () => {
    const target = strip.querySelector(selected);
    const rect = target?.getBoundingClientRect();
    if (!target || !rect?.width || !rect.height) {
      strip.removeAttribute("data-tab-track");
      previous = null;
      lastBox = "";
      return;
    }
    const bounds = strip.getBoundingClientRect();
    const x = rect.left - bounds.left + strip.scrollLeft - strip.clientLeft;
    const y = rect.top - bounds.top + strip.scrollTop - strip.clientTop;
    const box = [x, y, rect.width, rect.height].map(n => n.toFixed(2) + "px");
    const key = box.join(" ");
    if (key === lastBox && previous === target) return;
    // Do not animate first paint, resizing, relabeling or a change of layout.
    const slide = previous?.parentElement === strip && previous !== target;
    previous = target;
    lastBox = key;
    strip.dataset.tabTrack = slide ? "slide" : "still";
    ["x", "y", "width", "height"].forEach((name, index) => {
      strip.style.setProperty("--tab-" + name, box[index]);
    });
  };
  const resize = new ResizeObserver(place);
  const mutations = new MutationObserver(changes => {
    if (changes.some(change => change.type === "childList")) observe();
    place();
  });
  const observe = () => {
    resize.disconnect();
    mutations.disconnect();
    resize.observe(strip);
    mutations.observe(strip, { childList: true });
    for (const child of strip.children) {
      resize.observe(child);
      mutations.observe(child, {
        attributeFilter: ["aria-selected", "aria-pressed", "data-tab-selected", "class"],
      });
    }
  };
  observe();
  place();
  return () => {
    resize.disconnect();
    mutations.disconnect();
    strip.removeAttribute("data-tab-track");
    for (const name of ["x", "y", "width", "height"]) strip.style.removeProperty("--tab-" + name);
  };
}
