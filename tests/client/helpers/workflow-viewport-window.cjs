module.exports = async (web, step) => {
  const snapshot = (action) => web.executeJavaScript(`(async () => {
    const root = document.getElementById("root");
    const settle = async () => {
      for (let frame = 0; frame < 8; ++frame) await new Promise(requestAnimationFrame);
    };
    await settle();
    ${action}
    await settle();
    const view = root.getBoundingClientRect();
    const nodes = Array.from(root.querySelectorAll(".react-flow__node"), node => node.getBoundingClientRect());
    return {
      viewport: view.width,
      nodeWidth: nodes[0].width,
      visible: nodes.filter(r => r.width && r.left >= view.left && r.right <= view.right &&
        r.top >= view.top && r.bottom <= view.bottom).length,
    };
  })()`);
  step("initial layout");
  const start = await snapshot("");
  step("compact layout");
  const compact = await snapshot('root.style.width = "390px";');
  step("manual zoom");
  const manual = await snapshot('root.querySelector(".flow-controls button").click();');
  const resized = await snapshot('root.style.width = "660px";');
  step("restore fit");
  const fit = await snapshot('root.querySelector(".flow-controls button:last-child").click();');
  const restored = await snapshot('root.style.width = "390px";');
  return { start, compact, manual, resized, fit, restored };
};
module.exports.width = 940;
