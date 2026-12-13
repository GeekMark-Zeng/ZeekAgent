module.exports = async (web, step) => {
  const click = async (selector) => {
    const point = await web.executeJavaScript(`(async () => {
      for (let n = 0; n < 6; n++) await new Promise(requestAnimationFrame);
      const target = document.querySelector(${JSON.stringify(selector)});
      const box = target.getBoundingClientRect();
      return { x: Math.round(box.left + box.width / 2), y: Math.round(box.top + box.height / 2) };
    })()`);
    for (const type of ["mouseDown", "mouseUp"]) {
      web.sendInputEvent({ type, ...point, button: "left", clickCount: 1 });
    }
  };
  step("open resource");
  await click(".resource-card");
  const facts = await web.executeJavaScript(`(async () => {
    for (let n = 0; n < 6; n++) await new Promise(requestAnimationFrame);
    return [...document.querySelectorAll('[role="dialog"] dd')].map(element => {
      const box = element.getBoundingClientRect();
      return { x: box.left, width: box.width };
    });
  })()`);
  step("dismiss resource");
  await click('[role="dialog"] header button');
  return web.executeJavaScript(`(async () => {
    for (let n = 0; n < 6; n++) await new Promise(requestAnimationFrame);
    return {
      facts: ${JSON.stringify(facts)},
      windowCloseRequested: document.body.dataset.closeRequested === "true",
      drawerVisible: !!document.querySelector('[role="dialog"]'),
      returnedToCard: document.activeElement.matches(".resource-card"),
    };
  })()`);
};
