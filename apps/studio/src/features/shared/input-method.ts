export function isInputMethodKey(event: KeyboardEvent) {
  // Chromium may clear isComposing on the key that commits a Windows IME candidate.
  return event.isComposing || event.keyCode === 229;
}
