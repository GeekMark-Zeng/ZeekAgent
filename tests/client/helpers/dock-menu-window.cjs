const { once } = require("node:events");
const { copyFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");

module.exports = async (web, step) => {
  const menuFile = join(__dirname, "menu.html");
  copyFileSync(join(process.cwd(), "apps/studio/public/menu-shell.html"), menuFile);
  web.setWindowOpenHandler(({ url }) =>
    url === pathToFileURL(menuFile).href
      ? {
          action: "allow",
          overrideBrowserWindowOptions: {
            show: false,
            webPreferences: { sandbox: true, contextIsolation: true, backgroundThrottling: false },
          },
        }
      : { action: "deny" },
  );

  const waitFor = (condition) =>
    web.executeJavaScript(`(async () => {
    while (!(${condition})) await new Promise(requestAnimationFrame);
  })()`);
  const choose = async (trigger, option) => {
    step("open " + trigger);
    await waitFor(`document.querySelector('${trigger}')?.clientWidth`);
    const created = once(web, "did-create-window");
    await web.executeJavaScript(`document.querySelector('${trigger}').click()`);
    const [popup] = await created;
    step("mount " + trigger);
    await waitFor(
      "document.body.dataset.open && document.body.dataset.open !== document.body.dataset.closed",
    );
    await popup.webContents.executeJavaScript(`(async () => {
      for (let frame = 0; frame < 6; frame++) await new Promise(requestAnimationFrame);
      const item = document.querySelector('${option}');
      if (!item?.clientWidth) throw new Error("Missing menu option");
      window.opener.menuItem = new window.opener.WeakRef(item);
      item.click();
    })()`);
    step("close " + trigger);
    await waitFor("document.body.dataset.open === document.body.dataset.closed");
    popup.destroy();
    return web.executeJavaScript(`(async () => {
      for (let frame = 0; frame < 15; frame++) await new Promise(requestAnimationFrame);
      const count = Number(document.body.dataset.resizeErrors || 0);
      document.body.dataset.resizeErrors = "0";
      return count;
    })()`);
  };

  const visibleTabs = () => web.executeJavaScript(`(() => {
    const strip = document.querySelector(".dv-active-tab [data-dock-tab]").closest(".dv-tabs-container");
    const bounds = strip.getBoundingClientRect();
    const visible = [];
    const partial = [];
    for (const tab of strip.querySelectorAll(":scope > .dv-tab")) {
      const { left, right, width } = tab.getBoundingClientRect();
      const shown = Math.min(right, bounds.right) - Math.max(left, bounds.left);
      if (shown <= 0) continue;
      const id = tab.querySelector("[data-dock-tab]").dataset.dockTab;
      if (shown < width - 0.5) partial.push(id);
      else visible.push(id);
    }
    return { visible, partial };
  })()`);
  const panelErrors = await choose(".dock-icon-menu", '[data-option-value="changes"] button');
  const before = await visibleTabs();
  const motion = await web.executeJavaScript(`(async () => {
    const target = document.querySelector('[data-dock-tab="context"]');
    const strip = target.closest(".dv-tabs-container");
    const position = () => new DOMMatrix(getComputedStyle(strip, "::after").transform).m41;
    const start = position();
    target.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise(requestAnimationFrame);
    const samples = [];
    const until = performance.now() + 380;
    do {
      samples.push(position());
      await new Promise(requestAnimationFrame);
    } while (performance.now() < until);
    return { reduced: matchMedia("(prefers-reduced-motion: reduce)").matches,
      moved: samples.some(x => start < x && x < position()) };
  })()`);
  const overflowErrors = await choose(".dv-tabs-overflow-dropdown-default", '[data-dock-tab="checkpoints"]');
  const selected = await web.executeJavaScript(
    `document.querySelector('.dv-active-tab [data-dock-tab="checkpoints"]')?.clientWidth > 0`,
  );
  const narrow = await web.executeJavaScript(`(() => {
    const tab = document.querySelector('.dv-active-tab [data-dock-tab="checkpoints"]');
    tab.closest(".dv-tab").style.maxWidth = "100px";
    const close = tab.querySelector("button");
    close.focus();
    const gap = tab.getBoundingClientRect().right - close.getBoundingClientRect().right;
    const icon = tab.querySelector(".studio-dock-tab-icon").getBoundingClientRect();
    tab.closest(".dv-tab").style.removeProperty("max-width");
    return { closeOnRight: gap >= 0 && gap < 10, iconWidth: icon.width };
  })()`);
  // Only the temporary fixture is inspected. Retain no snapshot or reference to the menu.
  web.debugger.attach();
  try {
    await web.debugger.sendCommand("HeapProfiler.collectGarbage");
    const released = await web.executeJavaScript("window.menuItem.deref() === undefined");
    return { panelErrors, overflowErrors, selected, released, before, after: await visibleTabs(), ...narrow, motion };
  } finally {
    web.debugger.detach();
  }
};

module.exports.width = 1100;
