// Upload evidence must exercise an operable input or its real user-facing trigger.
const gestures = new Set([
  "browser_click",
  "browser_tap",
  "browser_press_key",
  "browser_press_keys",
  "browser_mouse_click_xy",
]);

exports.controlFileSelection = function controlFileSelection(page) {
  let userGesture = false;
  let selected = null;
  const observe = (chooser) => {
    selected = userGesture ? chooser.element() : null;
  };
  // Keep the native picker inside this automated page; file bytes still come only
  // from the existing scoped download-to-upload host capability.
  page.on("filechooser", observe);
  return {
    begin(tool) {
      userGesture = gestures.has(tool);
      if (
        userGesture ||
        tool === "browser_navigate" ||
        tool === "browser_reload"
      )
        selected = null;
    },
    async select(input, file) {
      const element = await input.elementHandle();
      const picked = selected;
      selected = null;
      const matches =
        element &&
        picked &&
        (await element.evaluate((node, opened) => node === opened, picked));
      if (
        !element ||
        !(await element.isEnabled()) ||
        (!(await element.isVisible()) && !matches)
      ) {
        throw new Error(
          "Use a visible upload control, or first click its visible button/label " +
            "to open this exact file input. A hidden-input assignment does not verify " +
            "the user's import entry. Do not replace the missing interaction with page script.",
        );
      }
      await input.setInputFiles(file);
    },
    dispose() {
      selected = null;
      page.off("filechooser", observe);
    },
  };
};
