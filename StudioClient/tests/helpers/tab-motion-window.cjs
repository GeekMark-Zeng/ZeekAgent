module.exports = async (web, step) => {
  web.debugger.attach();
  const motion = value => web.debugger.sendCommand("Emulation.setEmulatedMedia", {
    features: [{name: "prefers-reduced-motion", value}],
  });
  await motion("no-preference");
  step("measuring tab motion");
  const result = await web.executeJavaScript(`(async () => {
    const frame = () => new Promise(requestAnimationFrame);
    const find = selector => document.querySelector(selector);
    while (!find(".model-probe-action")) await frame();
    const card = find(".configured-model");
    const start = card.getBoundingClientRect().height;
    find(".model-probe-action").click();
    while (!find('[data-state="running"]')) await frame();
    const busy = card.getBoundingClientRect().height;
    window.settle(true);
    while (!find('[data-state="passed"]')) await frame();
    const end = card.getBoundingClientRect().height;
    const position = strip => {
      const style = getComputedStyle(strip, "::after");
      const matrix = new DOMMatrix(style.transform);
      return [matrix.m41, matrix.m42, parseFloat(style.width)];
    };
    const move = async (selector, target, axis) => {
      const strip = find(selector);
      const before = position(strip);
      const next = strip.children[target];
      next.click();
      await frame();
      const animations = strip.getAnimations({subtree:true})
        .filter(a => a.effect.pseudoElement === "::after");
      for (const animation of animations) {
        animation.pause();
        animation.currentTime = 70;
      }
      const middle = position(strip);
      animations.forEach(a => a.finish());
      await frame();
      const box = next.getBoundingClientRect();
      const parent = strip.getBoundingClientRect();
      const dest = [box.left - parent.left + strip.scrollLeft - strip.clientLeft,
        box.top - parent.top + strip.scrollTop - strip.clientTop, box.width];
      const final = position(strip);
      return {
        moved: (middle[axis] - before[axis]) * (dest[axis] - middle[axis]) > 0,
        aligned: final.every((n, i) => Math.abs(n - dest[i]) < .6),
      };
    };
    return { heights: [start,busy,end], moves: [
      await move(".settings-category-list", 6, 1),
      await move(".settings-scope-tabs", 1, 0),
      await move(".change-range-options", 1, 0),
      await move(".provider-intro .tabs", 0, 0),
    ] };
  })()`);
  step("changing selection during motion and resizing");
  result.retargeted = await web.executeJavaScript(`(async () => {
    const strip = document.querySelector(".settings-category-list");
    const frame = () => new Promise(requestAnimationFrame);
    const transitions = () => strip.getAnimations({subtree:true})
      .filter(a => a.effect.pseudoElement === "::after");
    const next = strip.children[3];
    strip.children[0].click();
    await frame();
    for (const animation of transitions()) animation.currentTime = 45;
    next.click();
    await frame();
    transitions().forEach(a => a.finish());
    strip.style.width = "175px";
    await frame();
    await frame();
    const style = getComputedStyle(strip, "::after");
    const y = new DOMMatrix(style.transform).m42;
    const box = next.getBoundingClientRect();
    return Math.abs(y - box.top + strip.getBoundingClientRect().top - strip.scrollTop) < .6 &&
      Math.abs(parseFloat(style.width) - box.width) < .6 && transitions().length === 0;
  })()`);
  await motion("reduce");
  result.reduced = await web.executeJavaScript(`(async () => {
    const strip = document.querySelector(".provider-intro .tabs");
    strip.children[1].click();
    await new Promise(requestAnimationFrame);
    const duration = parseFloat(getComputedStyle(strip, "::after").transitionDuration);
    const button = document.querySelector(".model-probe-action");
    button.click();
    while (!button.querySelector(".probe-spinner")) await new Promise(requestAnimationFrame);
    const spinner = button.querySelector(".probe-spinner");
    const angle = () => getComputedStyle(spinner).transform;
    const first = angle();
    await new Promise(resolve => setTimeout(resolve, 135));
    return { duration, spinning: first !== angle() };
  })()`);
  web.debugger.detach();
  return result;
};
module.exports.width = 1280;
