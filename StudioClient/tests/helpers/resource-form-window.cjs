module.exports = async (web, step) => {
  const read = (body) => web.executeJavaScript(`(async () => {
    for (let i = 0; i < 5; i++) await new Promise(requestAnimationFrame);
    const field = (key) => document.querySelector('[data-field="' + key + '"]');
    const control = (key) => field(key).querySelector("input, textarea, button");
    ${body}
  })()`);
  step("align local server controls");
  const initial = await read(`
    const rect = (node) => node.getBoundingClientRect();
    const line = node => [rect(node).top, rect(node).bottom];
    const side = node => [rect(node).left, rect(node).right];
    const [key, value] = field("env").querySelectorAll("input");
    return {
      name: line(control("name")), description: line(control("description")),
      command: side(control("command")), argument: side(control("args")),
      key: side(key), value: side(value), left: side(control("name")),
    };
  `);
  step("keyboard access to server description");
  for (const type of ["keyDown", "keyUp"]) web.sendInputEvent({ type, keyCode: "Tab" });
  const tabbed = await read('return document.activeElement === control("description");');
  step("reference menu anchors to the field");
  await read('window.showResource("createAgent");');
  await read('field("tools").scrollIntoView({ block: "center" });');
  await read('field("tools").querySelector(\'[aria-haspopup="listbox"]\').click();');
  const reference = await read(`
    const input = control("tools").getBoundingClientRect();
    const menu = document.querySelector(".menu-select-popover").getBoundingClientRect();
    return { width: menu.width, left: menu.left, inputWidth: input.width, inputLeft: input.left };
  `);
  for (const type of ["keyDown", "keyUp"]) web.sendInputEvent({ type, keyCode: "Escape" });
  const retained = await read(`
    return !!document.querySelector('[role="dialog"]') && !document.querySelector('.menu-select-popover');
  `);
  step("narrow resource dialog at large text size");
  await read(`
    window.showResource("createAgent");
    document.documentElement.style.fontSize = "21px";
  `);
  const compact = await read(`
    document.querySelector(".modal").style.width = "440px";
    const modal = document.querySelector(".modal-body");
    const box = key => control(key).getBoundingClientRect();
    return {
      overflow: modal.scrollWidth - modal.clientWidth,
      stacked: box("type").top > box("name").bottom && box("extends").top > box("type").bottom,
      width: box("model_ref").width, promptWidth: box("system_prompt").width,
    };
  `);
  step("long workspace paths at maximum text size");
  await read(`
    window.showResource("patchWorkspace");
    document.documentElement.style.fontSize = "24px";
  `);
  const workspace = await read(`
    const panel = document.querySelector(".workspace-edit-dialog");
    const body = panel.querySelector(".modal-body");
    const lowest = panel.querySelector('button[type="submit"]').getBoundingClientRect().bottom;
    return { scrollable: body.scrollHeight > body.clientHeight, footerVisible: lowest <= panel.getBoundingClientRect().bottom };
  `);
  return { initial, tabbed, compact, workspace, reference, retained };
};
module.exports.width = 1040;
