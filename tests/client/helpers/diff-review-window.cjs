module.exports = async (web, step) => {
  const read = () =>
    web.executeJavaScript(`(async () => {
    for (let i = 0; i < 5; i++) await new Promise(requestAnimationFrame);
    const [left, right] = document.querySelectorAll(".change-text-window");
    const top = pane => pane.querySelector('[data-index="2"]').getBoundingClientRect().top;
    return {
      offset: Math.abs(top(left) - top(right)),
      overflow: right.scrollWidth - right.clientWidth,
      height: right.clientHeight,
      viewport: innerHeight,
      count: right.querySelectorAll(".code-line").length,
    };
  })()`);
  step("unpaired insertion");
  const initial = await read();
  step("horizontal overflow");
  const end = await web.executeJavaScript(`(async () => {
    const [left, right] = document.querySelectorAll(".change-text-window");
    right.scrollLeft = right.scrollWidth;
    for (let i = 0; i < 8; i++) await new Promise(requestAnimationFrame);
    return { gap: right.scrollWidth - right.clientWidth - right.scrollLeft, left: left.scrollLeft };
  })()`);
  step("line wrapping");
  await web.executeJavaScript("document.querySelector('.review-wrap-action').click()");
  const wrapped = await read();
  step("synchronized scroll");
  const scroll = await web.executeJavaScript(`(async () => {
    const [left, right] = document.querySelectorAll(".change-text-window");
    right.scrollTop = 900;
    for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
    return [left.scrollTop, right.scrollTop];
  })()`);
  step("wrapped tail");
  const bottomGap = await web.executeJavaScript(`(async () => {
    const pane = document.querySelector(".change-text-window");
    pane.dispatchEvent(new KeyboardEvent("keydown", {key:"End", bubbles:true}));
    for (let i = 0; i < 8; i++) await new Promise(requestAnimationFrame);
    return pane.scrollHeight - pane.clientHeight - pane.scrollTop;
  })()`);
  step("maximized tooltip");
  const tipVisible = await web.executeJavaScript(`(async () => {
    document.querySelector(".review-max-action").click();
    await new Promise(requestAnimationFrame);
    const button = document.querySelector(".review-find-action");
    button.dispatchEvent(new PointerEvent("pointerover", {bubbles:true}));
    await new Promise(resolve => setTimeout(resolve, 1150));
    const tip = document.getElementById("zeek-tooltip");
    if (!tip || tip.querySelector("strong")?.textContent !== button.dataset.tooltip) return false;
    if (tip.querySelector("p")?.textContent !== "Ctrl+F") return false;
    const box = tip.getBoundingClientRect();
    tip.style.pointerEvents = "auto";
    return document.elementFromPoint(box.left+6, box.top+6) === tip;
  })()`);
  return { initial, wrapped, scroll, end, tipVisible, bottomGap };
};
module.exports.width = 720;
