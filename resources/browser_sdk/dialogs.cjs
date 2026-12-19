// A dialog response is scoped to one declared type and exact observed message.
exports.controlDialogs = function controlDialogs(page) {
  let expected;
  let failure = "";
  let handling = Promise.resolve();
  let closed = false;
  const onDialog = (dialog) => {
    const declaration = expected;
    expected = undefined;
    const actual = { type: dialog.type(), message: dialog.message() };
    const matches =
      declaration?.type === actual.type &&
      declaration?.message === actual.message;
    if (!declaration)
      failure ||= "Unexpected page dialog: " + JSON.stringify(actual);
    else if (!matches)
      failure ||=
        "Page dialog did not match the declared expectation: " +
        JSON.stringify(actual);
    handling = handling
      .then(async () => {
        if (!closed && matches && declaration.accept) await dialog.accept();
        else await dialog.dismiss();
      })
      .catch((error) => {
        failure ||= "Page dialog could not be settled: " + error.message;
      });
  };
  page.on("dialog", onDialog);
  return {
    expect(declaration) {
      if (expected)
        throw new Error("The previous expected page dialog was not observed.");
      expected = { ...declaration };
    },
    async settle(final = false) {
      await handling;
      if (failure) throw new Error(failure);
      if (final && expected)
        throw new Error("The expected page dialog was not observed.");
    },
    async dispose() {
      closed = true;
      await handling;
      page.removeListener("dialog", onDialog);
    },
  };
};
