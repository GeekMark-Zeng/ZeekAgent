import type { BaseWindow } from "electron";

export class BrowserWorkerPresentation {
  private visible = false;
  private manual = false;
  private executing = false;

  constructor(private window: BaseWindow) {}

  startAction() {
    this.executing = true;
    if (!this.visible) this.background();
  }

  finishAction() {
    this.executing = false;
    if (!this.visible) this.window.hide();
  }

  private background() {
    // A hidden HWND can stop Chromium's compositor mid-action even with timer throttling disabled.
    // Keep the original source drawing without taking focus, accepting input or displaying any pixels.
    this.window.setIgnoreMouseEvents(true);
    this.window.setFocusable(false);
    this.window.setOpacity(0);
    if (!this.window.isVisible()) this.window.showInactive();
  }

  setManual(manual: boolean) {
    this.manual = manual;
    const focusable = this.visible && manual;
    if (this.window.isFocusable() !== focusable) this.window.setFocusable(focusable);
  }

  show() {
    this.visible = true;
    this.setManual(this.manual);
    this.window.setOpacity(1);
    this.window.setIgnoreMouseEvents(false);
    if (!this.window.isVisible()) this.window.showInactive();
  }

  hide() {
    const focused = this.visible && this.window.isFocused();
    this.visible = false;
    if (this.executing) this.background();
    else {
      this.window.hide();
      this.window.setIgnoreMouseEvents(true);
      this.window.setFocusable(false);
    }
    return focused;
  }
}
