// Electron 45 routes JavaScript dialogs to native windows even when CDP handles them.
// Keep Blink's real callbacks, but replace only this owned page's native presentation.
exports.bindDialogs = function bindDialogs(contents) {
  if (process.versions.electron !== "45.7.0")
    throw new Error(
      "The owned dialog adapter requires the verified Electron 45.7.0 runtime.",
    );
  const defaults = contents.listeners("-run-dialog");
  if (defaults.length !== 1)
    throw new Error(
      "The owned page dialog contract changed; browser execution was not admitted.",
    );
  let pending;
  let closed = false;
  const answer = ({ accept = false, promptText = "" } = {}) => {
    const callback = pending;
    pending = undefined;
    callback?.(accept === true, promptText);
  };
  const run = (_info, callback) => {
    if (closed || pending) {
      callback(false, "");
      return;
    }
    pending = callback;
  };
  const cancel = () => answer();
  const dispose = () => {
    if (closed) return;
    closed = true;
    cancel();
    contents.removeListener("-run-dialog", run);
    contents.removeListener("-cancel-dialogs", cancel);
    contents.removeListener("destroyed", dispose);
    if (!contents.isDestroyed()) contents.on("-run-dialog", defaults[0]);
  };
  contents.removeListener("-run-dialog", defaults[0]);
  contents.on("-run-dialog", run);
  contents.on("-cancel-dialogs", cancel);
  contents.once("destroyed", dispose);
  return { answer, cancel, dispose };
};
