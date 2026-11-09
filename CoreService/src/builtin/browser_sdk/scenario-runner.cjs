// One action implementation is shared by native workers and the paired desktop host.
const { perform, snapshot, validateScripts } = require("./actions.cjs");
const { observe, readDocumentFocus } = require("./observations.cjs");
const { controlDialogs } = require("./dialogs.cjs");

exports.runScenario = async function runScenario({
  page,
  scenario,
  output,
  checkpoint,
  entryUrl,
  download,
  upload,
}) {
  const observations = observe(page, output);
  const dialogs = controlDialogs(page);
  // Intercept only this automated page's picker. The scoped upload action remains
  // the sole source of selected files; ordinary user browser tabs keep native pickers.
  const fileChooser = () => {};
  page.on("filechooser", fileChooser);
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(15000);
  const fixedEntry =
    "https://preview.zeek.invalid/" +
    scenario.entry_path.split("/").map(encodeURIComponent).join("/");
  const calls = [
    {
      tool: "browser_navigate",
      requirement: "Open fixed page",
      arguments: {
        url: fixedEntry,
      },
    },
    ...scenario.calls,
  ];
  const steps = [];
  try {
    for (let index = 0; index < calls.length; index++) {
      const call = calls[index];
      await checkpoint("intent", { index, tool: call.tool });
      let step;
      try {
        if (index === 0) await validateScripts(page, scenario.calls);
        const result = await perform(
          page,
          call.tool,
          call.tool === "browser_navigate" &&
            call.arguments.url === fixedEntry &&
            entryUrl
            ? { ...call.arguments, url: entryUrl }
            : call.arguments,
          output,
          index,
          observations,
          dialogs,
          download,
          upload,
        );
        await dialogs.settle(index === calls.length - 1);
        if (observations.error) throw new Error(observations.error);
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "success",
          ...result,
        };
      } catch (error) {
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "error",
          text: error.message.slice(0, 8000),
          files: [],
        };
        const focus = await readDocumentFocus(page);
        if (focus) step.document_focus = focus;
      }
      try {
        step.files.push(await snapshot(page, output, index));
      } catch (error) {
        step.snapshot_error = error.message.slice(0, 1000);
      }
      try {
        await dialogs.settle(index === calls.length - 1);
      } catch (error) {
        step.status = "error";
        step.text = error.message.slice(0, 8000);
      }
      await checkpoint("step", { index, step });
      steps.push(step);
      if (step.status === "error") break;
    }
    return steps;
  } finally {
    page.off("filechooser", fileChooser);
    await dialogs.dispose();
  }
};
