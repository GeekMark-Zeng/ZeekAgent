module.exports = async (web, step) => {
  const snapshot = () =>
    web.executeJavaScript(`(async () => {
  for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
  const area = document.querySelector(".message-scroll");
  const editor = document.querySelector("textarea");
  return {
    top: area.scrollTop, gap: area.scrollHeight - area.scrollTop - area.clientHeight,
    editor: editor.clientHeight, overflow: editor.scrollHeight > editor.clientHeight,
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
  return { initial, grown, edited, reading, continued };
};
