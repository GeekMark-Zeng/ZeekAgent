module.exports = async (web, step) => {
  const snapshot = () =>
    web.executeJavaScript(`(async () => {
  for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
  const area = document.querySelector(".message-scroll");
  const editor = document.querySelector("textarea");
  const field = editor.getBoundingClientRect();
  const messages = [...area.querySelectorAll(".message")];
  const behindEditor = messages.some(message => {
    const bounds = message.getBoundingClientRect();
    const y = bounds.top + bounds.height / 2;
    if (y < field.top || y >= field.bottom) return false;
    const hit = document.elementsFromPoint(bounds.left + bounds.width / 2, y);
    return hit[0] === editor && hit.includes(message);
  });
  return {
    top: area.scrollTop, gap: area.scrollHeight - area.scrollTop - area.clientHeight,
    editor: editor.clientHeight, overflow: editor.scrollHeight > editor.clientHeight,
    behindEditor,
    clearance: document.querySelector(".composer").getBoundingClientRect().top -
      messages.at(-1).getBoundingClientRect().bottom,
  };
})()`);
  step("focus");
  await web.executeJavaScript("document.querySelector('textarea').focus()");
  step("reading");
  const initial = await snapshot();
  await web.insertText("A line of a longer message.\n".repeat(32));
  step("edit");
  const grown = await snapshot();
  step("next character");
  await web.insertText("One more sentence.");
  step("settle edit");
  const edited = await snapshot();
  await web.executeJavaScript(
    "document.querySelector('.message-scroll').scrollTop = 240",
  );
  step("scroll");
  const reading = await snapshot();
  await web.insertText(" Keep reading.");
  step("continue");
  const continued = await snapshot();
  step("preview near the bottom of the visible transcript");
  const point = await web.executeJavaScript(`(async () => {
    const rail = document.querySelector(".message-navigation-marks");
    rail.scrollTop = rail.scrollHeight;
    for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
    const bounds = rail.lastElementChild.getBoundingClientRect();
    return { x: Math.round(bounds.left + bounds.width / 2), y: Math.round(bounds.top + bounds.height / 2) };
  })()`);
  web.sendInputEvent({ type: "mouseMove", ...point });
  const previewClearance = await web.executeJavaScript(`(async () => {
    for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
    const preview = document.querySelector(".message-navigation-preview");
    if (!preview) throw new Error("Missing preview for the last navigation mark");
    return document.querySelector(".composer").getBoundingClientRect().top - preview.getBoundingClientRect().bottom;
  })()`);
  return { initial, grown, edited, reading, continued, previewClearance };
};
