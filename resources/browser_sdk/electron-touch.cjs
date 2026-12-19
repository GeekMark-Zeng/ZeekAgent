// Main-frame observation runs in a private Chromium world. No supplied JavaScript,
// page globals, debugger handles or host capabilities cross this boundary.
function observeTap(selector) {
  const matches = document.querySelectorAll(selector);
  const target = matches[0];
  if (matches.length !== 1 || target.matches(":disabled,iframe,frame,object,embed"))
    throw new Error("A tap requires exactly one enabled control in the main document.");
  if (!target.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
    throw new Error("The requested touch target must be visible.");
  const rect = target.getBoundingClientRect();
  const x = Math.floor((Math.max(rect.left, 0) + Math.min(rect.right, innerWidth)) / 2);
  const y = Math.floor((Math.max(rect.top, 0) + Math.min(rect.bottom, innerHeight)) / 2);
  const hit = document.elementFromPoint(x, y);
  if (!hit || !target.contains(hit) || hit.closest(":disabled,[inert]"))
    throw new Error("The requested touch target is outside the viewport or obscured.");

  const events = [];
  const controller = new AbortController();
  const width = innerWidth;
  const height = innerHeight;
  let pointer;
  let contact;
  let invalid = false;
  const types = ["pointerdown", "touchstart", "pointerup", "touchend"];
  const observe = event => {
    if (!event.isTrusted) return;
    if (types[events.length] !== event.type || !event.composedPath().includes(target)) invalid = true;
    if (event.type.startsWith("pointer")) {
      if (event.type === "pointerdown") pointer = event.pointerId;
      if (event.pointerType !== "touch" || !event.isPrimary || event.pointerId !== pointer) invalid = true;
    } else if (event.changedTouches?.length === 1) {
      if (event.type === "touchstart") contact = event.changedTouches[0].identifier;
      if (event.changedTouches[0].identifier !== contact ||
          event.touches.length !== (event.type === "touchstart" ? 1 : 0)) invalid = true;
    } else invalid = true;
    events.push(event.type);
  };
  for (const type of [...types, "pointercancel", "touchcancel"])
    addEventListener(type, observe, { capture: true, passive: true, signal: controller.signal });
  return {
    x, y,
    finish() {
      controller.abort();
      if (invalid || events.length !== types.length || innerWidth !== width || innerHeight !== height)
        throw new Error("Chromium did not deliver one trusted touch sequence to the requested control.");
      return {
        events, pointer_type: "touch", contacts: 1, is_trusted: true,
        viewport_width: width, viewport_height: height,
      };
    },
    dispose() { controller.abort(); },
  };
}

exports.enableTouch = async function enableTouch(transport, page) {
  const send = (method, params = {}) => transport.sendCommand(method, params);
  await send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 1 });
  const invoke = async (fn, options) => {
    const reply = await send("Runtime.callFunctionOn", { functionDeclaration: fn.toString(), ...options });
    if (reply.exceptionDetails)
      throw new Error(reply.exceptionDetails.exception?.description?.split("\n")[0] || "Touch observation failed.");
    return reply.result;
  };
  return async (target, browserStep) => {
    // Seek and scroll only. Sending a click, even as a fallback, could operate twice.
    const locator = page.locator("css=" + target);
    await locator.waitFor({ state: "visible" });
    await locator.scrollIntoViewIfNeeded();
    if (!await locator.isEnabled()) throw new Error("The touch target is disabled.");
    const { frameTree } = await send("Page.getFrameTree");
    const { executionContextId } = await send("Page.createIsolatedWorld", {
      frameId: frameTree.frame.id,
      worldName: "zeek-touch-observation",
    });
    const { objectId } = await invoke(observeTap, {
      executionContextId, arguments: [{ value: target }],
    });
    if (!objectId) throw new Error("Chromium did not start touch observation.");
    const read = async fn => (await invoke(fn, { objectId, returnByValue: true })).value;
    let down = false;
    try {
      const point = await read(function () { return { x: this.x, y: this.y }; });
      down = true;
      await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [point] });
      await send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      down = false;
      const observed = await read(function () { return this.finish(); });
      return { browser_step: browserStep, target, ...observed };
    } finally {
      if (down) await send("Input.dispatchTouchEvent", { type: "touchCancel", touchPoints: [] }).catch(() => {});
      await read(function () { this.dispose(); }).catch(() => {});
      await send("Runtime.releaseObject", { objectId }).catch(() => {});
    }
  };
};
