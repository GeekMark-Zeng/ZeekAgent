module.exports = async (web, step) => {
  web.debugger.attach();
  const measure = async preference => {
    step("sampling status feedback: " + preference);
    await web.debugger.sendCommand("Emulation.setEmulatedMedia", {
      features: [{ name: "prefers-reduced-motion", value: preference }],
    });
    return web.executeJavaScript(`(async () => {
      const frame = () => new Promise(requestAnimationFrame);
      while (!document.querySelector(".toast-countdown-progress")) await frame();
      const read = selector => getComputedStyle(document.querySelector(selector));
      const sample = () => ({
        session: read(".session-running").transform,
        agent: read(".agent-menu-spinner").transform,
        directory: read(".hyper-running").transform,
        task: read(".hyper-spinning").transform,
        search: read(".conversation-search-loading").transform,
        changes: read(".change-refresh-loading svg").transform,
        browser: [read(".browser-loading-line").backgroundPosition, read(".browser-loading-line").opacity].join(),
        caret: read(".stream-caret").opacity,
        preview: read(".conversation-loading-preview i").opacity,
        text: read(".activity-loading").backgroundPosition,
        toast: read(".toast-countdown-progress").strokeDashoffset,
      });
      await frame();
      const first = sample();
      await new Promise(resolve => setTimeout(resolve, 90));
      const middle = sample();
      await new Promise(resolve => setTimeout(resolve, 90));
      const next = sample();
      return Object.fromEntries(Object.keys(first).map(key =>
        [key, first[key] !== middle[key] || first[key] !== next[key]]));
    })()`);
  };
  try {
    const normal = await measure("no-preference");
    const reduced = await measure("reduce");
    const refreshing = await web.executeJavaScript(`(() => {
      const action = document.querySelector(".change-refresh-loading");
      return { disabled: action.disabled, opacity: getComputedStyle(action).opacity };
    })()`);
    const stopped = await web.executeJavaScript(`(async () => {
      document.querySelector("main button").click();
      await new Promise(requestAnimationFrame);
      return !document.getAnimations().some(a => a.effect.getTiming().iterations === Infinity);
    })()`);
    return { normal, reduced, refreshing, stopped };
  } finally {
    web.debugger.detach();
  }
};
module.exports.width = 760;
